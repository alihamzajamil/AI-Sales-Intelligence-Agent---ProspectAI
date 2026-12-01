"""Control-flow errors for agent runs.

These are deliberately not `AppError`s: they describe the agent's own run (a refused
tool, an exhausted budget, a cancellation), not an HTTP request, and nodes handle them.
"""


class AgentError(Exception):
    pass


class ToolNotAllowedError(AgentError):
    """The tool doesn't exist, or isn't allowed in the current step."""


class ToolInputError(AgentError):
    """Arguments failed the tool's input schema. Not retried: the same input fails again."""


class ToolFailedError(AgentError):
    """The tool ran but failed (after retries, for transient problems)."""

    def __init__(self, tool: str, code: str, message: str) -> None:
        super().__init__(f"{tool} failed: {code}: {message}")
        self.tool = tool
        self.code = code


class BudgetExceededError(AgentError):
    def __init__(self, limit: str, value: int) -> None:
        super().__init__(f"The run reached its {limit} limit ({value}).")
        self.limit = limit


class RunCancelledError(AgentError):
    pass
