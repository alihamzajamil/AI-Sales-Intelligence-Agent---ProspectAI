"""Runs tools under the agent's policy: allow-lists, validation, budgets, retries, traces."""

import asyncio
import time
from typing import Any

import structlog
from pydantic import ValidationError
from sqlalchemy.exc import InterfaceError, OperationalError

from app.agents.context import RunContext
from app.agents.errors import ToolFailedError, ToolInputError, ToolNotAllowedError
from app.agents.tools.registry import TOOLS, ToolResult, ToolSpec
from app.ai.errors import LLMUnavailableError
from app.core.errors import AppError
from app.models.enums import TraceKind, TraceStatus

logger = structlog.get_logger(__name__)

# Which tools each step of the graph may use. Anything else is refused, whoever asks:
# this is what stops an LLM-planned step (or a prompt injection) from reaching tools that
# step has no business using.
NODE_TOOLS: dict[str, frozenset[str]] = {
    "search_candidates": frozenset({"search_leads", "search_companies"}),
    "refine_search": frozenset({"search_leads", "search_companies"}),
    "enrich": frozenset({"get_lead_details", "retrieve_company_information"}),
    "score": frozenset({"score_lead"}),
    "analyze": frozenset({"get_sales_playbook"}),
    "propose_actions": frozenset({"update_lead_status", "create_follow_up"}),
    "draft_outreach": frozenset({"generate_outreach"}),
}

# Worth retrying: the same call may well succeed a moment later.
_TRANSIENT = (TimeoutError, LLMUnavailableError, OperationalError, InterfaceError, ConnectionError)


def tool_schemas(names: frozenset[str]) -> list[dict[str, Any]]:
    """Descriptions and input schemas, for LLM steps that choose tools themselves."""
    return [
        {
            "name": TOOLS[name].name,
            "description": TOOLS[name].description,
            "input_schema": TOOLS[name].input_model.model_json_schema(),
        }
        for name in sorted(names)
    ]


class ToolExecutor:
    def __init__(self, ctx: RunContext) -> None:
        self._ctx = ctx

    async def call(self, node: str, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        ctx = self._ctx
        await ctx.check_cancelled()
        spec = self._authorise(node, tool_name)
        if spec is None:
            await ctx.trace(
                node=node,
                kind=TraceKind.TOOL,
                status=TraceStatus.REFUSED,
                tool_name=tool_name,
                input=arguments,
                error="Tool does not exist or is not allowed in this step.",
            )
            raise ToolNotAllowedError(f"'{tool_name}' is not allowed in step '{node}'.")

        ctx.check_tool_budget()
        if spec.llm_calls:
            ctx.check_llm_budget(spec.llm_calls)
        try:
            args = spec.input_model.model_validate(arguments)
        except ValidationError as exc:
            ctx.counters.tool_calls += 1
            details = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
                for e in exc.errors(include_input=False)
            )
            await ctx.trace(
                node=node,
                kind=TraceKind.TOOL,
                status=TraceStatus.ERROR,
                tool_name=tool_name,
                input=arguments,
                error=f"invalid input: {details}",
            )
            raise ToolInputError(details) from exc

        return await self._run_with_retries(node, spec, args)

    def _authorise(self, node: str, tool_name: str) -> ToolSpec | None:
        if tool_name not in NODE_TOOLS.get(node, frozenset()):
            return None
        return TOOLS.get(tool_name)

    async def _run_with_retries(self, node: str, spec: ToolSpec, args: Any) -> dict[str, Any]:
        ctx = self._ctx
        settings = ctx.settings
        attempts = 1 + settings.agent_tool_retries
        arguments = args.model_dump(mode="json")
        for attempt in range(1, attempts + 1):
            ctx.counters.tool_calls += 1
            started = time.perf_counter()
            try:
                result: ToolResult = await asyncio.wait_for(
                    spec.handler(ctx, args), timeout=settings.agent_tool_timeout_seconds
                )
            except _TRANSIENT as exc:
                await self._record_failure(node, spec, arguments, exc, attempt, started)
                if attempt == attempts:
                    raise ToolFailedError(
                        spec.name, _code(exc), str(exc) or type(exc).__name__
                    ) from exc
                await asyncio.sleep(settings.agent_tool_retry_backoff_seconds * 2 ** (attempt - 1))
                continue
            except AppError as exc:
                # Permanent for this input (not found, not permitted, invalid AI output...):
                # retrying would only repeat the failure.
                await self._record_failure(node, spec, arguments, exc, attempt, started)
                raise ToolFailedError(spec.name, exc.code, exc.message) from exc

            ctx.add_llm_usage(
                calls=result.llm_calls,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cost_usd=result.cost_usd,
            )
            await ctx.trace(
                node=node,
                kind=TraceKind.TOOL,
                status=TraceStatus.OK,
                tool_name=spec.name,
                input=arguments,
                output=result.data,
                attempt=attempt,
                latency_ms=int((time.perf_counter() - started) * 1000),
                input_tokens=result.input_tokens or None,
                output_tokens=result.output_tokens or None,
            )
            return result.data
        raise AssertionError("unreachable")

    async def _record_failure(
        self,
        node: str,
        spec: ToolSpec,
        arguments: dict[str, Any],
        exc: Exception,
        attempt: int,
        started: float,
    ) -> None:
        ctx = self._ctx
        # Throw away whatever the failed call left uncommitted before tracing it.
        await ctx.recover_session()
        logger.warning("agent_tool_failed", tool=spec.name, attempt=attempt, error=_code(exc))
        await ctx.trace(
            node=node,
            kind=TraceKind.TOOL,
            status=TraceStatus.ERROR,
            tool_name=spec.name,
            input=arguments,
            error=f"{_code(exc)}: {getattr(exc, 'message', None) or exc}",
            attempt=attempt,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


def _code(exc: Exception) -> str:
    if isinstance(exc, AppError):
        return exc.code
    if isinstance(exc, TimeoutError):
        return "timeout"
    return type(exc).__name__
