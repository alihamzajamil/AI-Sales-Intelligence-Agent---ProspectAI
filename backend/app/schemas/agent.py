import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.models.enums import AgentRunStatus, TraceKind, TraceStatus
from app.schemas.common import NoControlCharacters

Objective = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=10, max_length=2000),
    NoControlCharacters,
]


class AgentRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: Objective


class AgentRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    objective: str
    status: AgentRunStatus
    target_profile: dict[str, Any] | None
    result: dict[str, Any] | None
    error: str | None
    iterations: int
    tool_calls: int
    llm_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested_at: datetime | None
    created_at: datetime


class TraceStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    seq: int
    node: str
    kind: TraceKind
    tool_name: str | None
    status: TraceStatus
    attempt: int
    input: dict[str, Any] | None
    output: dict[str, Any] | None
    error: str | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    created_at: datetime
