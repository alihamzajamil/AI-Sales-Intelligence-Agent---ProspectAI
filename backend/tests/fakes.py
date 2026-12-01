"""Test doubles for the AI layer. Test-only: the application never ships fake AI output."""

import math
from collections.abc import Callable, Sequence
from typing import Any

from app.ai.provider import Completion, CompletionRequest, EmbeddingBatch

# Each keyword owns one dimension, so embeddings (and therefore semantic-search ranking)
# are fully predictable in tests.
EMBEDDING_KEYWORDS = ("invoice", "warehouse", "school", "hotel", "software")

Reply = str | tuple[str, str] | Exception


class ScriptedProvider:
    """Replays queued replies in order: a JSON string, (content, finish_reason), or an
    exception to raise. Every request is recorded for assertions."""

    def __init__(
        self,
        replies: Sequence[Reply] = (),
        *,
        embedding_dim: int = 1536,
        embedding_error: Exception | None = None,
    ) -> None:
        self._replies = list(replies)
        self._embedding_dim = embedding_dim
        self._embedding_error = embedding_error
        self.requests: list[CompletionRequest] = []
        self.embedded_texts: list[str] = []
        self.closed = False

    async def complete(self, request: CompletionRequest) -> Completion:
        self.requests.append(request)
        if not self._replies:
            raise AssertionError("ScriptedProvider ran out of replies")
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        content, finish_reason = reply if isinstance(reply, tuple) else (reply, "stop")
        return Completion(
            content=content,
            model="scripted-chat",
            input_tokens=1000,
            output_tokens=200,
            latency_ms=5,
            finish_reason=finish_reason,
        )

    async def embed(self, texts: Sequence[str]) -> EmbeddingBatch:
        if self._embedding_error is not None:
            raise self._embedding_error
        self.embedded_texts.extend(texts)
        return EmbeddingBatch(
            vectors=[keyword_vector(t, self._embedding_dim) for t in texts],
            model="scripted-embedding",
            input_tokens=10 * len(texts),
            latency_ms=3,
        )

    async def aclose(self) -> None:
        self.closed = True


def keyword_vector(text: str, dim: int = 1536) -> list[float]:
    lowered = text.lower()
    vector = [0.0] * dim
    for index, keyword in enumerate(EMBEDDING_KEYWORDS):
        vector[index] = float(lowered.count(keyword))
    # A small constant component keeps keyword-free texts from being zero vectors, which
    # have no defined cosine distance.
    vector[len(EMBEDDING_KEYWORDS)] = 0.1
    norm = math.sqrt(sum(v * v for v in vector))
    return [v / norm for v in vector]


SchemaHandler = Callable[[CompletionRequest], Reply]


class SchemaRoutedProvider(ScriptedProvider):
    """Answers each call according to the output schema it asks for.

    An agent run makes several kinds of model calls (objective, scoring, analysis,
    outreach, summary) in an order that depends on the data; routing by schema keeps
    tests independent of that order. Handlers may return a reply or an exception, and
    see the request, e.g. to answer with lead IDs that actually appear in it.
    """

    def __init__(self, handlers: dict[str, SchemaHandler], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._handlers = handlers
        self.calls_by_schema: dict[str, int] = {}

    async def complete(self, request: CompletionRequest) -> Completion:
        self.requests.append(request)
        name = request.schema_name
        self.calls_by_schema[name] = self.calls_by_schema.get(name, 0) + 1
        if name not in self._handlers:
            raise AssertionError(f"No handler for schema {name}")
        reply = self._handlers[name](request)
        if isinstance(reply, Exception):
            raise reply
        content, finish_reason = reply if isinstance(reply, tuple) else (reply, "stop")
        return Completion(
            content=content,
            model="scripted-chat",
            input_tokens=500,
            output_tokens=100,
            latency_ms=5,
            finish_reason=finish_reason,
        )
