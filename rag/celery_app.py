"""Celery application configured for the local Valkey queue (Step 4)."""

from __future__ import annotations

from celery import Celery

from rag.config import Settings, get_settings


def make_celery_app(settings: Settings) -> Celery:
    app = Celery("rag_platform", broker=settings.valkey_url)
    app.conf.update(
        task_default_queue="ingestion",
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        task_ignore_result=True,
        task_always_eager=settings.ingestion_eager,
        task_eager_propagates=settings.ingestion_eager,
        broker_connection_retry_on_startup=True,
        worker_prefetch_multiplier=1,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        beat_schedule={
            "evaluate-alerts": {
                "task": "rag.alerts.evaluate_all_tenants",
                "schedule": float(settings.alert_evaluation_interval_seconds),
            }
        },
    )
    return app


celery_app = make_celery_app(get_settings())
