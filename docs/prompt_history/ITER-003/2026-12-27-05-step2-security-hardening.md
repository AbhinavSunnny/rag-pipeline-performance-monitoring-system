# Prompt History — ITER-003 — Step 2 security hardening

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Record | ITER-003 / 2026-12-27-05 |
| Iteration / step | ITER-003 — Step 2 only security hardening correction |
| Date | 2026-12-27 |
| Status | Executed — Step 2 security hardened; awaiting owner review; Steps 3–7 not started |
| Prompt source | Session message row 3253 (`~/.hermes/state.db`); length 4530 characters |

## Prompt (verbatim)

````text
PROJECT 08 — STEP 2 SECURITY HARDENING

Implement fixes for all 8 high-priority findings from the read-only
security review. This is a code correction task, not a new design phase.

Inspect only the relevant Step 2 files and approved data model revision 0.6.

1. TENANT ISOLATION
- Validate tenant ownership of every approval target, requester,
  release candidate and evidence bundle.
- Fix quarantine_record and source_registry_change checks.
- Handle platform-owned source changes through explicit platform scope.
- Reject cross-tenant references.

2. DATABASE RLS AND PRIVILEGES
- Apply RLS to every tenant-owned table, including tenant-scoped
  child tables.
- Missing tenant context must fail closed.
- Remove broad application-role DML privileges.
- Prevent rag_app from modifying role/capability mappings or
  bypassing approval authorization.
- Apply least-privilege grants and test them using rag_app.

3. APPROVAL AND GATE ENFORCEMENT
- Prevent direct approval-state forgery.
- Enforce valid state transitions, quorum, distinct approvers,
  separation of duties and required gates.
- Prevent gate deletion, rebinding or result manipulation
  from bypassing failed checks.
- Evidence bundles must undergo actual validation before being
  marked validated.
- Quarantine release must require validated evidence.

4. AM-01 AND APPROVAL BINDING
- Enforce action_type, target_type, target_id, tenant,
  expiry and binding_digest consistency in database guards.
- Apply equivalent checks to verification waivers,
  config changes and source registry changes.
- Verify target approval_id matches the actual request.
- Include material configuration fields in binding validation.

5. CAPABILITIES AND REAUTHENTICATION
- Enforce capability scope against the actual approval target.
- Reject capabilities granted for unrelated scopes.
- Remove trust in caller-supplied reauthenticated_at timestamps.
- Use a trusted, session-bound, purpose-bound, short-lived,
  single-use reauthentication proof.
- Do not invent Q-016 policy defaults.

6. BINDING DIGEST
- Include all material proposed-action and target-row fields.
- Detect changes to config_key, scope, old_digest and new_digest.
- Use consistent versioned canonical serialization.
- Invalidate approval when bound content changes.

7. AUDIT INTEGRITY
- Compare the reconstructed chain against trusted signed anchors.
- Protect anchor records against modification and deletion.
- Detect truncation and head mismatches.
- Distinguish verified-but-unanchored events from externally
  anchored events.
- Do not claim external truncation protection using only
  a mutable database anchor.

8. AUDIT TENANT SAFETY
- Make event idempotency tenant-safe.
- Reject event ID reuse across tenants without disclosing
  another tenant's event.
- Verify outbox tenant_id matches payload tenant_id.
- Reject cross-tenant outbox injection.

MIGRATION AND TESTING
- Do not rewrite the existing applied migration 0001.
- Create a new Alembic migration 0002 for necessary corrections.
- Preserve compatibility with PostgreSQL 17 and existing packages.
- Add negative tests for every identified security vulnerability:
  cross-tenant access, RLS bypass, privilege escalation, forged
  approvals, gate tampering, invalid evidence, expired approvals,
  capability scope mismatch, reauthentication replay, changed
  binding fields, audit truncation and outbox tenant mismatch.
- Test both successful and rejected operations.
- Use existing dependencies and cached Docker images only.
- Run scripts/run_checks.sh --integration once after implementation.
- Record actual test results; never report an untested control as passed.

STRICT RESTRICTIONS
- Step 2 security correction only. Do not start Step 3.
- Preserve approved requirements, acceptance criteria,
  AD decisions and data model revision 0.6.
- Do not weaken existing approval or audit controls.
- No new dependencies unless absolutely necessary; stop and
  report before installing anything.
- No Docker pruning or cleanup.
- No Git commits or pushes.
- No unrelated files or Hermes skill/settings changes.
- Preserve Q-001 through Q-016 as unresolved.
- If an essential security fix conflicts with approved design,
  document the exact conflict instead of silently changing it.

Update the Step 2 implementation report, tracker and execution log.

FINAL REPORT:
List exact files changed, migration details, security fixes,
negative tests, test results, remaining risks and disk space.

Keep Step 2 awaiting owner approval. Stop afterward.
````

## Execution outcome

- Implemented all 8 high-priority fixes from the Step 2 read-only security review using additive Alembic migration `0002_security_hardening` (migration 0001 not rewritten) and updated Step 2 Python modules (`approvals.py`, `audit.py`, new `reauth.py`, new `evidence.py`).
- Added tenant ownership checks for requester, release candidate, evidence bundle and every approval target (including quarantine derived tenant and source-registry tenant/platform scope); added explicit platform scope on source registry changes; rejected cross-tenant references.
- Applied fail-closed RLS on 48 tenant-owned tables (direct, child, platform-aware), revoked broad `rag_app` DML, and granted least-privilege privileges (no writes on role/capability, approval, gate, evidence, identity or audit-anchor tables).
- Added DB guards for approval state transitions/quorum/SoD/required roles/proofs/gates/target validity/expiry (wall-clock `clock_timestamp()`), immutable gates/anchor records, evidence validation function and record, validated-evidence requirement for quarantine release, AM-01 and application guard binding checks, binding v2 canonical JSON with proposed action/target snapshot and material config fields, scoped capability checks, HMAC single-use session/purpose-bound reauth proofs with mandatory TTL (no Q-016 defaults), audit anchor comparison/truncation reporting, and tenant-safe audit idempotency/outbox.
- Added negative tests for cross-tenant access, RLS fail-closed, privilege escalation, forged approvals, gate tampering, invalid evidence, expired approvals/proofs, capability scope mismatch, reauth replay/expiry, changed binding fields, audit truncation and outbox tenant mismatch.
- Final verification (once): `scripts/run_checks.sh --integration` — ruff check/format pass, mypy 14 files pass, unit 8 passed, integration 16 passed, exit 0. No new dependencies; no Docker pruning/cleanup; no Git commits/pushes.
- Updated Step 2 implementation report (revision 0.2), tracker (D-036, change log v0.29), phase execution log (Entry 024) and this prompt record. Step 2 remains awaiting owner approval; Q-001..Q-016 unresolved.
- Prompt verbatim equality verified against session message row 3253.
