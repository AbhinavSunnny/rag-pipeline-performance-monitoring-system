# Prompt History — ITER-002 — Step 4 final corrections (revision 0.2)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Record | ITER-002 / 2026-12-27-12 |
| Iteration / step | ITER-002 — Step 4 (technology selection per component), final corrections |
| Date | 2026-12-27 |
| Status | Executed — Step 4 document revised to revision 0.2; TD-01..TD-20 remain proposed awaiting owner approval; Step 5 not started |
| Prompt source | Session message row 2668 (`~/.hermes/state.db`), exact content below; length 2539 characters |

## Prompt (verbatim)

````text
PROJECT 08 — FINAL STEP 4 CORRECTIONS

Make one focused correction to the existing Step 4 technology-selection
document before owner approval.

1. OBJECT STORAGE
Remove MinIO as the default selection because its upstream repository
is archived and unmaintained.
Use:
- Local filesystem storage for development and tests.
- An S3-compatible object-storage interface for production.
- Require object-lock/retention capability for protected audit evidence.
Evaluate SeaweedFS as an optional self-hosted candidate, not an
automatic replacement.

2. LICENCE REGISTER
Correct the licence classification:
- Loki: AGPLv3.
- Tempo: AGPLv3.
- k6: AGPLv3.
- GitHub Actions: record service terms and billing separately;
  do not classify it as AGPL/BUSL software.
Record any relevant commercial distribution or network-use
licensing considerations.

3. LOCAL HARDWARE
Design separate resource profiles:
- Minimal local development profile.
- Optional observability/integration profile.
- Full staging/production reference profile.

Use the actual development constraints: Apple M1, 16 GB RAM,
256 GB internal storage. The last reported free disk space was
approximately 32 GB; treat this as something to recheck.

Do not require every infrastructure service to run simultaneously.
Keep Keycloak and heavy observability services optional locally
but preserve production integration and security testing.

Recalculate the 4–6 GB estimate as an estimate, not a measured result.
Provide service-level memory and disk assumptions.

4. VERSION COMPATIBILITY
Verify pinned versions and compatibility for Python, FastAPI,
PostgreSQL, pgvector, Celery, Valkey and the other selected components.
PostgreSQL 17 remains supported; retain it if justified rather
than upgrading merely to use the newest major version.

5. DOCUMENTATION AND VALIDATION
Update the technology decision register, risk register, tracker,
execution log and prompt history only where required.
Preserve TD-01 through TD-20 identifiers wherever possible.
Do one focused consistency validation.

STRICT RESTRICTIONS:
- No code, DDL, migrations, installations or downloads.
- Do not change approved requirements, acceptance criteria,
  AD-01 through AD-10 or the approved data model.
- Do not approve TD-01 through TD-20.
- Do not start Step 5.
- Do not modify Hermes skills, references or settings.
- No Git operations.

Return exact files changed, corrected decisions, compatibility,
licence and resource findings, validation results and remaining
owner decisions.

Stop for owner approval.
````

## Execution outcome

- Revised `docs/architecture/2026-12-27-iter002-step4-technology-selection.md` to **revision 0.2** with the requested final corrections:
  1. **Object storage:** MinIO removed as default selection (upstream archived/unmaintained); ObjectStore interface now uses local filesystem driver for development/tests and S3-compatible object-storage interface for staging/production; production requires object-lock/retention capability for protected audit evidence (or external WORM store); SeaweedFS is an optional self-hosted candidate for evaluation only, not an automatic replacement; TD-07/11/12/14/17/18/20 and component/deployment sections updated.
  2. **Licence register (§3.1):** Loki AGPLv3; Tempo AGPLv3; k6 AGPLv3; GitHub Actions recorded as service terms and billing, not AGPL/BUSL software; commercial distribution and AGPL network-use considerations noted; MinIO recorded as removed; SeaweedFS expected Apache 2.0 to verify.
  3. **Local hardware (§4):** actual constraints Apple M1, 16 GB RAM, 256 GB internal storage, last reported ~32 GB free to recheck; three profiles (minimal local development; optional observability/integration; full staging/production reference); Keycloak and heavy observability optional locally while production integration/security tests remain mandatory in integration/CI/staging; service-level memory/disk estimates provided; 4–6 GB prior estimate explicitly withdrawn as non-measured; Apple Silicon arm64 and disk constraints recorded.
  4. **Version compatibility (§5):** matrix added covering Python 3.12.x, FastAPI 0.128.x/Pydantic v2, PostgreSQL 17.x (retained; supported to Nov 2029), pgvector 0.8.7, Celery 5.5.x/Kombu 5.7.x, Valkey 8.x, Keycloak 26.x, OTel/VictoriaMetrics/Loki 3.x/Tempo 2.x, Caddy 2.x, parsing libraries, pgBackRest and test tools; exact patches/digests to confirm at implementation.
  5. **Risk register:** RK-02/RK-04/RK-05/RK-11 updated; RK-13 (object storage capability/local-FS divergence) and RK-14 (M1 arm64/disk) added.
- TD-01..TD-20 identifiers preserved; all remain proposed awaiting owner approval; no approval granted.
- Updated `docs/iteration_tracker.md` (D-027, Step 4 rows/roadmap, change log v0.20) and `docs/phase_execution_log.md` (Entry 016).
- No code, DDL, migrations, installations, downloads or Git operations; no changes to approved requirements, acceptance criteria, AD-01..AD-10, data model revision 0.6 or APIC/UIV; no Step 5 work; no Hermes skill/reference/settings edits.
- Prompt verbatim equality verified against session message row 2668.
