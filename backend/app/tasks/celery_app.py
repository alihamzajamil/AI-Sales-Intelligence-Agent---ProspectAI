from typing import Any

from celery import Celery
from celery.signals import setup_logging

from app.core.config import get_settings
from app.core.logging import configure_logging

celery_app = Celery("prospectai", broker=str(get_settings().celery_broker_url))
celery_app.conf.update(
    # Acknowledge only after the job finishes, and requeue if the worker dies mid-job, so
    # a crashed worker's run is picked up again (and resumes from its checkpoint).
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # One job at a time per worker process: agent runs are long and uneven.
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    # Results live in Postgres (agent_runs); Celery's result store would only duplicate them.
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
)
celery_app.autodiscover_tasks(["app.tasks"], related_name="agent")


@setup_logging.connect
def _configure_worker_logging(**_: Any) -> None:
    # Handling this signal stops Celery installing its own logging, so worker output is
    # the same structured (JSON in containers) format as the API's.
    settings = get_settings()
    configure_logging(settings.log_level, json_output=settings.log_json)
