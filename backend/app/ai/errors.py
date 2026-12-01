"""Errors raised by the AI layer, mapped to HTTP responses like any other `AppError`.

Each one says what went wrong in terms an operator can act on, without leaking prompts,
model output or credentials into the response.
"""

from fastapi import status

from app.core.errors import AppError


class LLMNotConfiguredError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "llm_not_configured"

    def __init__(self) -> None:
        super().__init__(
            "No AI provider is configured. Set LLM_API_KEY (and LLM_BASE_URL / LLM_MODEL "
            "for non-OpenAI providers) to enable AI features."
        )


class LLMUnavailableError(AppError):
    """The provider couldn't be reached or kept failing after retries (timeouts,
    connection errors, rate limits, 5xx)."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "llm_unavailable"


class LLMRequestRejectedError(AppError):
    """The provider refused the request: bad credentials, unknown model, or a request it
    doesn't support. Retrying won't help; the configuration needs fixing."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "llm_request_rejected"


class LLMOutputError(AppError):
    """The model answered, but not in a usable form (invalid JSON, wrong schema, empty or
    truncated output, wrong embedding size) even after repair attempts."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "llm_invalid_output"
