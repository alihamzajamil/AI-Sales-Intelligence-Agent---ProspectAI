"""Schema-validated LLM calls: the single entry point AI features use.

A call succeeds only if the model's reply parses as JSON *and* validates against the
caller's Pydantic schema. Invalid output gets a bounded number of repair attempts, in
which the model is shown its validation errors; if it still fails, the caller receives
`LLMOutputError`, never a partially valid or guessed value.
"""

import json
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

import structlog
from pydantic import BaseModel, ValidationError

from app.ai.errors import LLMNotConfiguredError, LLMOutputError
from app.ai.guard import (
    GuardReport,
    UntrustedField,
    new_nonce,
    render_untrusted,
    scan_fields,
    system_policy,
)
from app.ai.provider import ChatMessage, Completion, CompletionRequest, LLMProvider
from app.core.config import Settings
from app.core.rate_limit import RateLimiter

logger = structlog.get_logger(__name__)

_CODE_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)
_MILLION = Decimal(1_000_000)


@dataclass
class LLMUsage:
    """Totals across every attempt of one logical call (repairs cost money too)."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))

    def add(self, completion: Completion, settings: Settings) -> None:
        self.calls += 1
        self.input_tokens += completion.input_tokens
        self.output_tokens += completion.output_tokens
        self.latency_ms += completion.latency_ms
        self.cost_usd += (
            Decimal(completion.input_tokens) * settings.llm_input_cost_per_million
            + Decimal(completion.output_tokens) * settings.llm_output_cost_per_million
        ) / _MILLION


@dataclass(frozen=True)
class StructuredResult[T: BaseModel]:
    value: T
    usage: LLMUsage
    model: str
    attempts: int
    guard: GuardReport


def parse_json_object(content: str) -> object:
    """Parse model output as JSON, tolerating a code fence or stray text around it.

    Some providers wrap JSON in ```json fences or add a sentence despite instructions;
    the object itself is still validated strictly afterwards.
    """
    fenced = _CODE_FENCE.match(content)
    text = fenced.group(1) if fenced else content.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(text[start : end + 1])


def _validation_summary(exc: ValidationError) -> str:
    # Location and message only: never echo the model's (possibly long) input back.
    return "; ".join(
        f"{'.'.join(str(part) for part in err['loc']) or '(root)'}: {err['msg']}"
        for err in exc.errors(include_input=False)[:10]
    )


def _parse[T: BaseModel](content: str, schema: type[T]) -> tuple[T | None, str | None]:
    try:
        data = parse_json_object(content)
    except json.JSONDecodeError as exc:
        return None, f"The response was not valid JSON ({exc.msg} at position {exc.pos})."
    try:
        return schema.model_validate(data), None
    except ValidationError as exc:
        return None, f"The JSON did not match the schema: {_validation_summary(exc)}."


class StructuredLLM:
    def __init__(
        self,
        provider: LLMProvider | None,
        settings: Settings,
        *,
        limiter: RateLimiter | None = None,
    ) -> None:
        self._provider = provider
        self._settings = settings
        self._limiter = limiter

    @property
    def configured(self) -> bool:
        return self._provider is not None

    async def generate[T: BaseModel](
        self,
        *,
        task: str,
        instructions: str,
        schema: type[T],
        untrusted: Sequence[UntrustedField] = (),
        user_id: uuid.UUID | None = None,
    ) -> StructuredResult[T]:
        """Run one structured LLM task.

        `instructions` must be written by us (trusted); anything derived from records,
        imports or users goes in `untrusted`, which is fenced off and scanned.
        """
        if self._provider is None:
            raise LLMNotConfiguredError()
        if user_id is not None and self._limiter is not None:
            # Fail closed: if the budget can't be checked, don't spend money.
            await self._limiter.hit(
                f"llm:user:{user_id}",
                limit=self._settings.llm_calls_per_user_per_hour,
                window_seconds=3600,
                fail_open=False,
            )

        guard = scan_fields(untrusted)
        if guard.suspicious:
            logger.warning(
                "untrusted_content_flagged",
                task=task,
                sources=guard.flagged_sources,
                patterns=sorted({f.pattern for f in guard.findings}),
            )

        nonce = new_nonce()
        schema_json = schema.model_json_schema()
        system = (
            f"{system_policy(nonce)}\n"
            f"Output: a JSON object matching this JSON Schema:\n{json.dumps(schema_json)}"
        )
        user = instructions
        if untrusted:
            user += f"\n\nData:\n{render_untrusted(untrusted, nonce)}"
        messages = [ChatMessage("system", system), ChatMessage("user", user)]

        usage = LLMUsage()
        max_attempts = 1 + self._settings.llm_max_repair_attempts
        problem: str | None = None
        for attempt in range(1, max_attempts + 1):
            completion = await self._provider.complete(
                CompletionRequest(
                    messages=tuple(messages), schema_name=schema.__name__, json_schema=schema_json
                )
            )
            usage.add(completion, self._settings)
            value, problem = _parse(completion.content, schema)
            if value is not None:
                return StructuredResult(
                    value=value,
                    usage=usage,
                    model=completion.model,
                    attempts=attempt,
                    guard=guard,
                )
            if completion.finish_reason == "length":
                problem = f"The response was cut off by the output token limit. {problem}"
            logger.warning("llm_output_invalid", task=task, attempt=attempt, problem=problem)
            messages += [
                ChatMessage("assistant", completion.content),
                ChatMessage(
                    "user",
                    f"{problem} Reply again with only a JSON object that matches the schema.",
                ),
            ]

        raise LLMOutputError(
            "The AI model did not return a valid result.",
            details={"task": task, "attempts": max_attempts, "last_problem": problem},
        )
