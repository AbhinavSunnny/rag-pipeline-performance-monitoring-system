from datetime import UTC, datetime

from backend.db.approvals import (
    BINDING_VERSION,
    canonical_binding_json,
    compute_binding_digest,
)
from backend.db.audit import (
    GENESIS_PREVIOUS_HASH,
    canonical_event_bytes,
    compute_event_hash,
)


def _binding(**overrides):
    payload = {
        "action_type": "config_change",
        "target_type": "config_change",
        "target_id": "change_1",
        "tenant_id": "tenant_1",
        "environment": "development",
        "release_candidate_id": None,
        "evidence_bundle_id": "bundle_1",
        "proposed_action": {"config_key": "retrieval.threshold", "old_digest": "old"},
        "target_snapshot": {
            "change_id": "change_1",
            "config_key": "retrieval.threshold",
            "scope_type": "tenant",
            "scope_id": "tenant_1",
            "old_digest": "old",
            "new_digest": "new",
        },
    }
    payload.update(overrides)
    return compute_binding_digest(**payload)


def test_binding_digest_is_deterministic_and_field_sensitive() -> None:
    first = _binding()
    second = _binding()
    changed = _binding(environment="staging")
    assert first == second
    assert first != changed
    assert len(first) == 64
    assert f'"binding_version":{BINDING_VERSION}' in canonical_binding_json(
        **_binding_payload_for_canonical()
    )


def _binding_payload_for_canonical():
    return {
        "action_type": "config_change",
        "target_type": "config_change",
        "target_id": "change_1",
        "tenant_id": "tenant_1",
        "environment": "development",
        "release_candidate_id": None,
        "evidence_bundle_id": "bundle_1",
        "proposed_action": {"config_key": "retrieval.threshold", "old_digest": "old"},
        "target_snapshot": {"config_key": "retrieval.threshold", "old_digest": "old"},
    }


def test_binding_digest_detects_material_config_and_scope_changes() -> None:
    base_snapshot = {
        "change_id": "change_1",
        "config_key": "retrieval.threshold",
        "scope_type": "tenant",
        "scope_id": "tenant_1",
        "old_digest": "old",
        "new_digest": "new",
    }
    base = _binding(target_snapshot=base_snapshot)
    for key, value in (
        ("config_key", "retrieval.other"),
        ("scope_type", "knowledge_base"),
        ("scope_id", "kb_1"),
        ("old_digest", "old_changed"),
        ("new_digest", "new_changed"),
    ):
        changed = {**base_snapshot, key: value}
        assert _binding(target_snapshot=changed) != base, key
    assert _binding(tenant_id="tenant_2") != base
    assert _binding(proposed_action={"config_key": "other"}) != base


def test_audit_canonical_hash_depends_on_previous_hash_and_fields() -> None:
    event = {
        "event_id": "evt_1",
        "tenant_id": "tenant_1",
        "chain_seq": 1,
        "occurred_at": datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC),
        "actor_id": None,
        "action": "test.action",
        "object_type": "thing",
        "object_id": "thing_1",
        "before_ref": None,
        "after_ref": None,
        "version_ids": {},
        "correlation_id": "corr_1",
        "approval_id": None,
        "outcome": "ok",
        "previous_event_hash": GENESIS_PREVIOUS_HASH,
    }
    canonical = canonical_event_bytes(event)
    assert canonical.startswith(b'{"action":"test.action"')
    assert b"2026-12-27T10:00:00.000000Z" in canonical
    first = compute_event_hash(GENESIS_PREVIOUS_HASH, event)
    assert len(first) == 64
    assert first == compute_event_hash(GENESIS_PREVIOUS_HASH, event)
    event_changed = {**event, "outcome": "different"}
    assert first != compute_event_hash(GENESIS_PREVIOUS_HASH, event_changed)
    next_hash = "a" * 64
    assert first != compute_event_hash(next_hash, event)
