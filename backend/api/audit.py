"""Audit-write helpers for API mutation endpoints."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine

from backend.api.context import Principal, scoped_connection
from backend.db.audit import append_audit_event


def append_denied_audit(
    engine: Engine,
    principal: Principal,
    *,
    action: str,
    object_type: str,
    object_id: str,
    reason: str,
    approval_id: str | None = None,
    correlation_id: str | None = None,
) -> None:
    """Audit a rejected authenticated mutation attempt without masking the error."""

    version_ids: dict[str, Any] = {"reason": reason}
    try:
        with scoped_connection(engine, principal.tenant_id, "rag_approval_writer") as connection:
            append_audit_event(
                connection,
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                action=action,
                object_type=object_type,
                object_id=object_id,
                outcome="denied",
                approval_id=approval_id,
                correlation_id=correlation_id,
                version_ids=version_ids,
            )
    except Exception:
        # A rejected request must still receive its original error if the
        # denied-attempt audit cannot be written.
        return
