import asyncio
import uuid
from typing import Any

import psycopg
import structlog
from celery import Task
from sqlalchemy.exc import InterfaceError, OperationalError

from app.agents.runner import execute_run, mark_run_failed
from app.core.config import get_settings
from app.tasks.celery_app import celery_app

logger = structlog.get_logger(__name__)

# Infrastructure hiccups that a retry can fix. Everything about the research itself
# (tools, models, limits) is handled inside the run and never reaches this level.
RETRYABLE = (OperationalError, InterfaceError, psycopg.OperationalError, ConnectionError)


class AgentRunTask(Task):
    def on_failure(
        self,
        exc: BaseException,
        task_id: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        einfo: Any,
    ) -> None:
        # Retries are exhausted (or the error wasn't retryable): record it on the run so
        # it doesn't sit in "running" forever.
        logger.error("agent_task_failed", task_id=task_id, error=repr(exc))
        asyncio.run(
            mark_run_failed(
                uuid.UUID(args[0]),
                get_settings(),
                f"The background job failed ({type(exc).__name__}). Start a new run to retry.",
            )
        )


@celery_app.task(
    bind=True,
    base=AgentRunTask,
    name="agent.run",
    autoretry_for=RETRYABLE,
    max_retries=2,
    retry_backoff=2,
    retry_backoff_max=60,
    retry_jitter=True,
)
def run_agent_task(self: Task, run_id: str) -> str:
    status = asyncio.run(execute_run(uuid.UUID(run_id), get_settings()))
    return status.value
