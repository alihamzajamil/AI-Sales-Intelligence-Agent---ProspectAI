"""Per-run context: session, budgets, cancellation and tracing, shared by nodes and tools."""

import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import structlog
from pydantic import BaseModel
from pydantic_core import to_jsonable_python
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.errors import BudgetExceededError, RunCancelledError
from app.ai.embeddings import EmbeddingService
from app.ai.guard import UntrustedField
from app.ai.structured import StructuredLLM, StructuredResult
from app.core.config import Settings
from app.core.errors import AppError
from app.models import AgentRun, AgentTraceStep, User
from app.models.enums import TraceKind, TraceStatus

logger = structlog.get_logger(__name__)

# Trace payloads are for humans reading a timeline; very long values are cut down.
_MAX_TRACE_TEXT = 2000


def _trim(value: Any) -> Any:
    """JSON-safe copy of a trace payload with long strings and lists shortened."""
    data = to_jsonable_python(value)

    def walk(item: Any) -> Any:
        if isinstance(item, str):
            return item if len(item) <= _MAX_TRACE_TEXT else item[:_MAX_TRACE_TEXT] + "…"
        if isinstance(item, list):
            return [walk(i) for i in item[:50]]
        if isinstance(item, dict):
            return {k: walk(v) for k, v in item.items()}
        return item

    return walk(data)


@dataclass
class RunCounters:
    """Source of truth for run totals. Kept in Python and written to the run row on every
    commit, so a rollback after a failed tool can't lose them."""

    graph_steps: int = 0
    tool_calls: int = 0
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))

    @classmethod
    def from_run(cls, run: AgentRun) -> "RunCounters":
        return cls(
            graph_steps=run.iterations,
            tool_calls=run.tool_calls,
            llm_calls=run.llm_calls,
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            cost_usd=run.cost_usd,
        )


class RunContext:
    def __init__(
        self,
        *,
        session: AsyncSession,
        run: AgentRun,
        actor: User,
        settings: Settings,
        llm: StructuredLLM,
        embeddings: EmbeddingService,
    ) -> None:
        self.session = session
        self.run = run
        self.actor = actor
        self.settings = settings
        self.structured_llm = llm
        self.embeddings = embeddings
        self.counters = RunCounters.from_run(run)
        self._seq = 0

    async def start(self) -> None:
        # Continue numbering after any steps from an earlier attempt of this run.
        last = await self.session.scalar(
            select(func.max(AgentTraceStep.seq)).where(AgentTraceStep.run_id == self.run.id)
        )
        self._seq = last or 0

    # --- persistence ---

    async def commit(self) -> None:
        run, c = self.run, self.counters
        run.iterations = c.graph_steps
        run.tool_calls = c.tool_calls
        run.llm_calls = c.llm_calls
        run.input_tokens = c.input_tokens
        run.output_tokens = c.output_tokens
        run.cost_usd = c.cost_usd
        await self.session.commit()

    async def recover_session(self) -> None:
        """Discard a failed step's uncommitted work and reload what the run depends on.

        Rolling back expires every loaded object, and reading an expired attribute in
        async code would fail, so the run and the acting user are re-read explicitly.
        """
        await self.session.rollback()
        await self.session.refresh(self.run)
        await self.session.refresh(self.actor)

    async def trace(
        self,
        *,
        node: str,
        kind: TraceKind,
        status: TraceStatus,
        tool_name: str | None = None,
        input: Any = None,
        output: Any = None,
        error: str | None = None,
        attempt: int = 1,
        latency_ms: int | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        self._seq += 1
        self.session.add(
            AgentTraceStep(
                run_id=self.run.id,
                seq=self._seq,
                node=node,
                kind=kind,
                status=status,
                tool_name=tool_name,
                input=_trim(input) if input is not None else None,
                output=_trim(output) if output is not None else None,
                error=error[:_MAX_TRACE_TEXT] if error else None,
                attempt=attempt,
                latency_ms=latency_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        )
        # Committed immediately so the UI can follow progress while the run continues.
        await self.commit()

    # --- budgets and cancellation ---

    async def check_cancelled(self) -> None:
        requested = await self.session.scalar(
            select(AgentRun.cancel_requested_at).where(AgentRun.id == self.run.id)
        )
        if requested is not None:
            raise RunCancelledError("The run was cancelled.")

    def check_tool_budget(self) -> None:
        if self.counters.tool_calls >= self.settings.agent_max_tool_calls:
            raise BudgetExceededError("tool call", self.settings.agent_max_tool_calls)

    def check_llm_budget(self, needed: int = 1) -> None:
        if self.counters.llm_calls + needed > self.settings.agent_max_llm_calls:
            raise BudgetExceededError("LLM call", self.settings.agent_max_llm_calls)

    def add_llm_usage(
        self, *, calls: int, input_tokens: int, output_tokens: int, cost_usd: Decimal
    ) -> None:
        c = self.counters
        c.llm_calls += calls
        c.input_tokens += input_tokens
        c.output_tokens += output_tokens
        c.cost_usd += cost_usd

    # --- LLM calls made directly by nodes ---

    async def call_llm[T: BaseModel](
        self,
        *,
        node: str,
        task: str,
        instructions: str,
        schema: type[T],
        untrusted: list[UntrustedField],
    ) -> StructuredResult[T]:
        await self.check_cancelled()
        self.check_llm_budget()
        started = time.perf_counter()
        try:
            result = await self.structured_llm.generate(
                task=task,
                instructions=instructions,
                schema=schema,
                untrusted=untrusted,
                user_id=self.actor.id,
            )
        except AppError as exc:
            # A failed call may still have been billed (e.g. invalid output twice), but
            # the provider didn't tell us its usage, so only the attempt is counted.
            self.counters.llm_calls += 1
            await self.trace(
                node=node,
                kind=TraceKind.LLM,
                status=TraceStatus.ERROR,
                input={"task": task, "data_fields": [f.source for f in untrusted]},
                error=f"{exc.code}: {exc.message}",
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
            raise
        usage = result.usage
        self.add_llm_usage(
            calls=usage.calls,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=usage.cost_usd,
        )
        if result.guard.suspicious:
            await self.trace(
                node=node,
                kind=TraceKind.GUARD,
                status=TraceStatus.OK,
                output={
                    "flagged_sources": result.guard.flagged_sources,
                    "patterns": sorted({f.pattern for f in result.guard.findings}),
                    "handling": "treated as data; instructions ignored",
                },
            )
        await self.trace(
            node=node,
            kind=TraceKind.LLM,
            status=TraceStatus.OK,
            input={"task": task, "data_fields": [f.source for f in untrusted]},
            output=result.value.model_dump(mode="json"),
            latency_ms=usage.latency_ms,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            attempt=result.attempts,
        )
        return result
