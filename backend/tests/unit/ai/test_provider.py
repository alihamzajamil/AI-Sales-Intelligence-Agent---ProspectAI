"""The real OpenAI-compatible adapter, exercised against a stubbed HTTP transport.

No network access: httpx2.MockTransport answers in place of the provider, so request
construction, SDK retries and error translation all run for real.
"""

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from app.ai.errors import LLMOutputError, LLMRequestRejectedError, LLMUnavailableError
from app.ai.provider import ChatMessage, CompletionRequest, OpenAICompatibleProvider
from app.core.config import Settings

Handler = Callable[[httpx2.Request], httpx2.Response]
REQUEST = CompletionRequest(
    messages=(ChatMessage("system", "policy"), ChatMessage("user", "question")),
    schema_name="Verdict",
    json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
)


def _chat_response(
    content: str | None = '{"ok": true}', finish_reason: str = "stop"
) -> dict[str, object]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 0,
        "model": "test-model-2026",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
        "usage": {"prompt_tokens": 42, "completion_tokens": 7, "total_tokens": 49},
    }


class Recorder:
    def __init__(self, *responses: httpx2.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, Exception):
            raise response
        return response

    def body(self, index: int = 0) -> Any:
        return json.loads(self.requests[index].content)


def _provider(
    settings: Settings, recorder: Recorder, **overrides: object
) -> OpenAICompatibleProvider:
    configured = settings.model_copy(
        update={
            "llm_api_key": SecretStr("sk-test-not-real"),
            "llm_base_url": "https://llm.example/v1",
            "llm_model": "test-model",
            "llm_max_retries": 0,
            **overrides,
        }
    )
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(recorder))
    return OpenAICompatibleProvider(configured, http_client=client)


async def test_json_object_request_shape_and_parsed_completion(settings: Settings) -> None:
    recorder = Recorder(httpx2.Response(200, json=_chat_response()))
    provider = _provider(settings, recorder)

    completion = await provider.complete(REQUEST)

    request = recorder.requests[0]
    assert str(request.url) == "https://llm.example/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-test-not-real"
    body = recorder.body()
    assert body["model"] == "test-model"
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_tokens"] == settings.llm_max_output_tokens
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert completion.content == '{"ok": true}'
    assert (completion.input_tokens, completion.output_tokens) == (42, 7)
    assert completion.model == "test-model-2026"
    assert completion.finish_reason == "stop"


async def test_json_schema_mode_and_alternative_token_parameter(settings: Settings) -> None:
    recorder = Recorder(httpx2.Response(200, json=_chat_response()))
    provider = _provider(
        settings,
        recorder,
        llm_structured_output_mode="json_schema",
        llm_max_tokens_param="max_completion_tokens",
    )

    await provider.complete(REQUEST)

    body = recorder.body()
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "Verdict", "schema": REQUEST.json_schema, "strict": False},
    }
    assert "max_completion_tokens" in body and "max_tokens" not in body


async def test_transient_server_errors_are_retried(settings: Settings) -> None:
    recorder = Recorder(
        httpx2.Response(503, json={"error": {"message": "overloaded"}}),
        httpx2.Response(200, json=_chat_response()),
    )
    provider = _provider(settings, recorder, llm_max_retries=1)

    completion = await provider.complete(REQUEST)

    assert len(recorder.requests) == 2
    assert completion.content == '{"ok": true}'


@pytest.mark.parametrize(
    ("response", "error", "message"),
    [
        (httpx2.Response(500, json={"error": {"message": "boom"}}), LLMUnavailableError, "failed"),
        (
            httpx2.Response(429, json={"error": {"message": "slow down"}}),
            LLMUnavailableError,
            "rate limiting",
        ),
        (
            httpx2.Response(401, json={"error": {"message": "bad key"}}),
            LLMRequestRejectedError,
            "credentials",
        ),
        (
            httpx2.Response(404, json={"error": {"message": "no such model"}}),
            LLMRequestRejectedError,
            "model",
        ),
        (
            httpx2.Response(400, json={"error": {"message": "bad param"}}),
            LLMRequestRejectedError,
            "HTTP 400",
        ),
        (httpx2.ReadTimeout("timed out"), LLMUnavailableError, "timed out"),
        (httpx2.ConnectError("refused"), LLMUnavailableError, "connect"),
    ],
)
async def test_failures_are_translated_into_actionable_errors(
    settings: Settings,
    response: httpx2.Response | Exception,
    error: type[Exception],
    message: str,
) -> None:
    provider = _provider(settings, Recorder(response))

    with pytest.raises(error, match=message):
        await provider.complete(REQUEST)


async def test_errors_never_leak_the_api_key(settings: Settings) -> None:
    provider = _provider(settings, Recorder(httpx2.Response(401, json={"error": {"message": "x"}})))

    with pytest.raises(LLMRequestRejectedError) as caught:
        await provider.complete(REQUEST)

    assert "sk-test-not-real" not in str(caught.value.message) + str(caught.value.details)


@pytest.mark.parametrize("content", [None, ""])
async def test_empty_responses_are_rejected(settings: Settings, content: str | None) -> None:
    provider = _provider(settings, Recorder(httpx2.Response(200, json=_chat_response(content))))

    with pytest.raises(LLMOutputError, match="empty"):
        await provider.complete(REQUEST)


def _embedding_response(indexes: list[int], dim: int = 3) -> dict[str, object]:
    return {
        "object": "list",
        "model": "embed-test",
        "data": [
            {"object": "embedding", "index": i, "embedding": [float(i)] * dim} for i in indexes
        ],
        "usage": {"prompt_tokens": 6, "total_tokens": 6},
    }


async def test_embeddings_are_returned_in_input_order(settings: Settings) -> None:
    recorder = Recorder(httpx2.Response(200, json=_embedding_response([2, 0, 1])))
    provider = _provider(settings, recorder)

    batch = await provider.embed(["a", "b", "c"])

    assert [v[0] for v in batch.vectors] == [0.0, 1.0, 2.0]
    assert batch.input_tokens == 6
    assert recorder.body()["input"] == ["a", "b", "c"]
    assert recorder.body()["model"] == settings.embedding_model


async def test_embedding_count_mismatch_is_an_error(settings: Settings) -> None:
    provider = _provider(settings, Recorder(httpx2.Response(200, json=_embedding_response([0]))))

    with pytest.raises(LLMOutputError, match="Expected 2 embeddings"):
        await provider.embed(["a", "b"])


async def test_separate_embedding_endpoint_and_key(settings: Settings) -> None:
    recorder = Recorder(httpx2.Response(200, json=_embedding_response([0])))
    provider = _provider(
        settings,
        recorder,
        embedding_base_url="https://embeddings.example/v1",
        embedding_api_key=SecretStr("embed-key"),
    )

    await provider.embed(["a"])

    assert str(recorder.requests[0].url) == "https://embeddings.example/v1/embeddings"
    assert recorder.requests[0].headers["authorization"] == "Bearer embed-key"
