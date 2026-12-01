"""LLM provider abstraction.

The rest of the application depends on the `LLMProvider` protocol, never on an SDK.
`OpenAICompatibleProvider` implements it for any service exposing the OpenAI Chat
Completions and Embeddings APIs (OpenAI, Groq, OpenRouter, Together, vLLM, Ollama, ...),
so switching models or vendors is configuration, not code.
"""

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

# The OpenAI SDK's own HTTP layer (httpx 2.x, published as `httpx2`), installed with
# `openai`. A custom client is only passed in tests, to stub the network.
import httpx2
import openai
import structlog
from openai import AsyncOpenAI

from app.ai.errors import LLMOutputError, LLMRequestRejectedError, LLMUnavailableError
from app.core.config import Settings
from app.core.errors import AppError

logger = structlog.get_logger(__name__)

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str


@dataclass(frozen=True)
class CompletionRequest:
    messages: tuple[ChatMessage, ...]
    # Name and JSON schema of the expected output, used in `json_schema` mode.
    schema_name: str
    json_schema: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Completion:
    content: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    finish_reason: str | None


@dataclass(frozen=True)
class EmbeddingBatch:
    vectors: list[list[float]]
    model: str
    input_tokens: int
    latency_ms: int


class LLMProvider(Protocol):
    async def complete(self, request: CompletionRequest) -> Completion: ...

    async def embed(self, texts: Sequence[str]) -> EmbeddingBatch: ...

    async def aclose(self) -> None: ...


def _translate(exc: openai.OpenAIError, operation: str) -> AppError:
    """Map SDK exceptions onto the application's error vocabulary.

    The SDK has already retried transient failures by the time we see them, so anything
    transient that reaches here is reported as "unavailable".
    """
    if isinstance(exc, openai.APITimeoutError):
        return LLMUnavailableError(f"The AI provider timed out during {operation}.")
    if isinstance(exc, openai.APIConnectionError):
        return LLMUnavailableError(f"Couldn't connect to the AI provider during {operation}.")
    if isinstance(exc, openai.RateLimitError):
        return LLMUnavailableError(
            f"The AI provider is rate limiting requests ({operation}). Try again shortly."
        )
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return LLMRequestRejectedError(
            "The AI provider rejected the credentials. Check LLM_API_KEY / EMBEDDING_API_KEY."
        )
    if isinstance(exc, openai.NotFoundError):
        return LLMRequestRejectedError(
            f"The AI provider doesn't recognise the configured model or endpoint ({operation})."
        )
    if isinstance(exc, openai.APIStatusError):
        if exc.status_code >= 500:
            return LLMUnavailableError(f"The AI provider failed during {operation}.")
        return LLMRequestRejectedError(
            f"The AI provider rejected the {operation} request (HTTP {exc.status_code}).",
            details={"provider_status": exc.status_code},
        )
    return LLMUnavailableError(f"Unexpected AI provider error during {operation}.")


class OpenAICompatibleProvider:
    def __init__(
        self, settings: Settings, *, http_client: httpx2.AsyncClient | None = None
    ) -> None:
        if settings.llm_api_key is None:
            raise ValueError("OpenAICompatibleProvider requires LLM_API_KEY")
        self._settings = settings
        self._chat_client = AsyncOpenAI(
            api_key=settings.llm_api_key.get_secret_value(),
            base_url=settings.llm_base_url,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            http_client=http_client,
        )
        embedding_key = settings.embedding_api_key or settings.llm_api_key
        embedding_base_url = settings.embedding_base_url or settings.llm_base_url
        self._embedding_client = (
            self._chat_client
            if settings.embedding_api_key is None and settings.embedding_base_url is None
            else AsyncOpenAI(
                api_key=embedding_key.get_secret_value(),
                base_url=embedding_base_url,
                timeout=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
                http_client=http_client,
            )
        )

    async def complete(self, request: CompletionRequest) -> Completion:
        settings = self._settings
        kwargs: dict[str, Any] = {
            "model": settings.llm_model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "temperature": settings.llm_temperature,
            settings.llm_max_tokens_param: settings.llm_max_output_tokens,
        }
        if settings.llm_structured_output_mode == "json_schema":
            kwargs["response_format"] = {
                "type": "json_schema",
                # strict=False: strict mode only accepts a subset of JSON Schema that
                # ordinary Pydantic schemas don't fit. Our own validation is the guarantee.
                "json_schema": {
                    "name": request.schema_name,
                    "schema": request.json_schema,
                    "strict": False,
                },
            }
        else:
            kwargs["response_format"] = {"type": "json_object"}

        started = time.perf_counter()
        try:
            response = await self._chat_client.chat.completions.create(**kwargs)
        except openai.OpenAIError as exc:
            logger.warning("llm_call_failed", model=settings.llm_model, error=type(exc).__name__)
            raise _translate(exc, "text generation") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)

        if not response.choices:
            raise LLMOutputError("The AI provider returned no choices.")
        choice = response.choices[0]
        content = choice.message.content
        if not content:
            raise LLMOutputError("The AI provider returned an empty response.")
        usage = response.usage
        completion = Completion(
            content=content,
            model=response.model or settings.llm_model,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
            latency_ms=latency_ms,
            finish_reason=choice.finish_reason,
        )
        # Sizes and timings only: prompts and outputs can contain customer data.
        logger.info(
            "llm_call",
            model=completion.model,
            input_tokens=completion.input_tokens,
            output_tokens=completion.output_tokens,
            latency_ms=latency_ms,
            finish_reason=completion.finish_reason,
        )
        return completion

    async def embed(self, texts: Sequence[str]) -> EmbeddingBatch:
        started = time.perf_counter()
        try:
            response = await self._embedding_client.embeddings.create(
                model=self._settings.embedding_model, input=list(texts)
            )
        except openai.OpenAIError as exc:
            logger.warning("embedding_call_failed", error=type(exc).__name__)
            raise _translate(exc, "embedding") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)

        if len(response.data) != len(texts):
            raise LLMOutputError(
                f"Expected {len(texts)} embeddings but the provider returned {len(response.data)}."
            )
        # Providers usually return inputs in order, but the API only guarantees `index`.
        vectors = [item.embedding for item in sorted(response.data, key=lambda d: d.index)]
        logger.info("embedding_call", count=len(texts), latency_ms=latency_ms)
        return EmbeddingBatch(
            vectors=vectors,
            model=response.model or self._settings.embedding_model,
            input_tokens=response.usage.prompt_tokens if response.usage else 0,
            latency_ms=latency_ms,
        )

    async def aclose(self) -> None:
        await self._chat_client.close()
        if self._embedding_client is not self._chat_client:
            await self._embedding_client.close()
