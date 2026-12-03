import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models.enums import EvaluationRunStatus, EvaluationSuite


class EvaluationDatasetRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    version: str
    item_count: int
    checksum_sha256: str


class EvaluationRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    suite: EvaluationSuite
    status: EvaluationRunStatus
    config: dict[str, Any]
    metrics: dict[str, Any] | None
    started_at: datetime
    finished_at: datetime | None
    dataset: EvaluationDatasetRef


class EvaluationResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_key: str
    strategy: str
    expected: dict[str, Any] | None
    predicted: dict[str, Any] | None
    score: float | None
    passed: bool | None
    details: dict[str, Any] | None
