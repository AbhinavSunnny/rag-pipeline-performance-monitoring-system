"""Celery task wrapper for Step 4 ingestion.

PostgreSQL remains authoritative for job/stage state and checkpoints; the
queue only dispatches item work. A worker can be restarted/resumed at any time
because succeeded stages are skipped by the service.
"""

from __future__ import annotations

from rag.celery_app import celery_app
from rag.config import get_settings


@celery_app.task(name="rag.health.ping")
def ping_task(marker_path: str | None = None) -> dict[str, str]:
    """Lightweight worker liveness round-trip for live broker/worker verification."""
    if marker_path:
        from pathlib import Path

        Path(marker_path).write_text("pong")
    return {"status": "pong"}


@celery_app.task(name="rag.ingestion.process_item")
def process_item_task(
    item_id: str,
    tenant_id: str,
    actor_id: str | None = None,
) -> dict[str, str]:
    from backend.db.engine import make_engine
    from backend.services.ingestion import IngestionService, PipelineConfig
    from backend.services.object_store import LocalFilesystemObjectStore

    settings = get_settings()
    service = IngestionService(
        make_engine(settings.database_url),
        LocalFilesystemObjectStore(settings.object_store_path),
        config=PipelineConfig(tokenizer_encoding=settings.tokenizer_encoding),
    )
    return service.process_item(item_id, tenant_id, actor_id=actor_id)


def _alert_metric_provider(settings: object) -> object:
    base = getattr(settings, "victoria_metrics_url", None)

    def metric_provider(signal: str) -> float | None:
        if not base:
            return None
        import httpx

        try:
            response = httpx.get(
                f"{str(base).rstrip('/')}/api/v1/query",
                params={"query": signal},
                timeout=5.0,
            )
            response.raise_for_status()
            payload = response.json()
            result = (payload.get("data") or {}).get("result") or []
            if not result:
                return None
            value = result[0].get("value")
            if isinstance(value, list) and len(value) == 2:
                return float(value[1])
        except Exception:
            return None
        return None

    return metric_provider


@celery_app.task(name="rag.alerts.evaluate_tenant")
def evaluate_alerts_tenant_task(tenant_id: str) -> list[dict[str, object]]:
    """Evaluate enabled alert rules for one tenant (Celery Beat entrypoint)."""
    from backend.db.engine import make_engine
    from backend.services.alerts import AlertService

    settings = get_settings()
    engine = make_engine(settings.database_url)
    service = AlertService(engine, metric_provider=_alert_metric_provider(settings))  # type: ignore[arg-type]
    return service.evaluate_tenant(tenant_id)


@celery_app.task(name="rag.alerts.evaluate_all_tenants")
def evaluate_alerts_all_tenants_task() -> list[dict[str, object]]:
    """Beat entrypoint; evaluates every tenant; unavailable metrics remain explicit no_data."""
    from sqlalchemy import text

    from backend.db.engine import make_engine
    from backend.services.alerts import AlertService

    settings = get_settings()
    engine = make_engine(settings.database_url)
    with engine.connect() as connection:
        tenants = connection.execute(text("SELECT tenant_id FROM tenant")).scalars().all()
    service = AlertService(engine, metric_provider=_alert_metric_provider(settings))  # type: ignore[arg-type]
    results: list[dict[str, object]] = []
    for tenant_id in tenants:
        for item in service.evaluate_tenant(str(tenant_id)):
            results.append({"tenant_id": tenant_id, **item})
    return results
