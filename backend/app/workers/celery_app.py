"""
Celery Application setup and configuration.
Uses Redis broker and result backend.
"""

from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "legal_analyzer_workers",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.REDIS_URL,
    include=["app.workers.tasks", "app.workers.comprehension_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    broker_connection_retry_on_startup=True,
)
