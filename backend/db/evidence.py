"""Evidence bundle validation service for ITER-003 Step 2 hardening."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text


class EvidenceValidationError(ValueError):
    """Raised when evidence cannot be validated."""


def validate_evidence_bundle(
    connection: Connection, *, bundle_id: str, validated_by: str
) -> dict[str, Any]:
    """Invoke the database validation function for a tenant evidence bundle.

    The SQL function is SECURITY DEFINER, requires the transaction-local tenant
    context, checks every evidence reference resolves, marks items validated,
    records the validation run and moves the bundle to ``validated``.
    """

    try:
        connection.execute(
            text("SELECT validate_evidence_bundle(:bundle_id, :validated_by)"),
            {"bundle_id": bundle_id, "validated_by": validated_by},
        )
    except Exception as exc:
        raise EvidenceValidationError(str(exc)) from exc
    row = (
        connection.execute(
            text("SELECT * FROM evidence_bundle WHERE bundle_id = :bundle_id"),
            {"bundle_id": bundle_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise EvidenceValidationError("evidence bundle not found")
    return dict(row)
