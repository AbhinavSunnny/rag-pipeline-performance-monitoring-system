# ITER-005 Step 3 — Conditional Acceptance, Implementation Exit Review and Production-Readiness Recommendation

| Field | Value |
|---|---|
| Iteration / step | ITER-005 Step 3 (conditional acceptance and exit closure) |
| Status | **Approved — 2026-12-28** by the project owner ("Approve Step 3 and close ITER-005."); **ITER-005 closed 2026-12-28** by explicit owner decision with the 8 verified-automated, 23 partial and 14 blocked/pending criteria and all outstanding obligations carried forward. Conditional provider/golden-set/real-source verification remains **blocked/pending owner-supplied decisions**; closure is not an unqualified 45-AC acceptance and **production promotion is NOT approved** |
| Revision | 0.1 (2026-12-28); approval recorded 2026-12-28 |
| Approval | Owner instruction 2026-12-28: "Approve Step 3 and close ITER-005." Step 3 approved; ITER-005 closed 2026-12-28 with recorded blocked/pending/partial criteria and outstanding obligations carried forward (tracker D-078) |
| Prior approval | Step 2 approved 2026-12-28 by owner with all reported limitations explicitly carried forward and five categories recorded outstanding (tracker D-077); Step 2 complete |
| Authorisation | Owner instruction 2026-12-28: "Approve ITER-005 Step 2 with all reported limitations explicitly carried forward. Record hosted CI, licence/OSV review, SOPS, staging and external OIDC verification as outstanding. Begin Step 3 only: conditional provider, real-source and golden-set evaluation using owner-approved decisions. No automatic dependency upgrades or production promotion. Update tracker and stop for owner review." |
| Basis | ITER-005 plan Step 3; acceptance criteria register `docs/acceptance_criteria.md` (45 criteria: AC-01..AC-26, AC-46..AC-64); Step 2 report and recorded limitations; final 45-AC matrix `docs/operations/2026-12-28-iter005-step3-ac-evidence-matrix.md`; Q-001..Q-016 remain unresolved |

## 1. Scope, constraint and conditional gate

Step 3 is conditional in the approved ITER-005 plan: provider/golden-set/quality acceptance requires owner-resolved Q-005/Q-011 (provider choice and credentials policy) and Q-007/Q-010 (golden set and thresholds); real-source ingestion requires Q-012/Q-013 (source pins/licences and platform ownership). The owner instruction opened Step 3 for conditional provider, real-source and golden-set evaluation "using owner-approved decisions", but **no owner-approved decisions, credentials policy, golden-set dataset, thresholds, source pins or licences were supplied** with it and none exists in the tracker. In line with the standing rule against inventing values for Q-001..Q-016, the conditional verification was not executed with invented inputs: no provider adapter, credential, threshold, golden set or real source was configured, and those criteria are recorded blocked/pending in the matrix. No code, dependency, Git, production or destructive changes were made in this pass.

Inputs required from the owner to unblock the conditional evaluation:

1. Provider choice/model adapter and credentials policy (Q-005, Q-011) — no credentials belong in the repository.
2. Golden-set dataset, its version/location, and explicit evaluation thresholds (Q-007, Q-010).
3. Real preloaded-source pins (release tag + commit or snapshot date), licence + reference per source, and platform ownership decision (Q-012, Q-013).
4. SLO/threshold/error-budget and efficiency-baseline decisions (Q-001, Q-003), plus remaining Q-004..Q-016.

## 2. Conditional provider, real-source and golden-set evaluation — gate status

| Evaluation component | Required owner input | Supplied in this instruction | Status | What exists (fixture/automated only) |
|---|---|---|---|---|
| Provider-backed answering/quality | Provider/model choice and credentials policy (Q-005, Q-011) | No | **Blocked/pending** | Deterministic `DeterministicTestProvider` + hashed bag-of-token test embeddings; synthetic supported/partial/out-of-scope/conflict/premise/citation tests only |
| Golden-set evaluation and quality gate | Golden-set dataset/version and explicit thresholds (Q-007, Q-010) | No | **Blocked/pending** | Isolated `rag_eval` database/role evaluation harness; synthetic metric heuristics; explicit test-input thresholds; gate pass/fail recording |
| Real preloaded sources | Source pins, licences + references, platform ownership (Q-012, Q-013) | No | **Blocked/pending** | Fixture-protocol source registry lifecycle (five approved names as synthetic fixture records, synthetic licence marker), snapshot/diff/parity/staleness and isolation tests only |
| SLO/efficiency/baseline acceptance | SLO/error-budget targets and selected workflow baseline (Q-001, Q-003) | No | **Blocked/pending** | Local k6 `/health` latency measurements and instrumentation/metrics foundations only; no SLO or efficiency threshold invented |
| Operational alert/incident quality windows | Reviewed alert/incident sample or window policy | No | **Blocked/pending** | Alert dispositions, dedupe, time-boxed suppression and incident/evidence flows implemented and tested; no operational sample exists |

**Conditional gate verdict:** conditional acceptance cannot be signed off in this pass; provider/golden-set/real-source and SLO-related ACs remain blocked/pending with no invented values.

## 3. Final 45-AC verification summary

Full matrix: `docs/operations/2026-12-28-iter005-step3-ac-evidence-matrix.md` (one row per criterion, with executed evidence and gaps).

| Status | Count | Criteria |
|---|---:|---|
| Verified (automated) | 8 | AC-07, AC-08, AC-10, AC-12, AC-20, AC-21, AC-58, AC-64 |
| Partial | 23 | AC-01, AC-03, AC-06, AC-09, AC-11, AC-15, AC-17, AC-18, AC-19, AC-22, AC-24, AC-25, AC-26, AC-52, AC-54, AC-55, AC-56, AC-57, AC-59, AC-60, AC-61, AC-62, AC-63 |
| Blocked/pending | 14 | AC-02, AC-04, AC-05, AC-13, AC-14, AC-16, AC-23, AC-46, AC-47, AC-48, AC-49, AC-50, AC-51, AC-53 |
| Total | 45 | AC-01..AC-26, AC-46..AC-64 |

- "Verified (automated)" means the criterion's automated/structural checks were executed and matched within the stated scope; it is not an unqualified pass on human-judgement thresholds.
- Latest executed full evidence run is the final ITER-005 Step 2 run `scripts/run_checks.sh --integration` (2026-12-28, exit 0): ruff check pass, ruff format 194 files, mypy 69 source files, unit 77 passed, integration 60 passed. No test was re-run in this docs-only Step 3 pass.
- No criterion is marked passed without executed evidence; human-review, provider, golden-set, real-source, operational-history and production-environment evidence remain open as recorded.

## 4. Implementation exit review

| Exit criterion (ITER-005 plan §6) | Assessment | Basis |
|---|---|---|
| All three authorised steps implemented with targeted verification evidence | **Met for the authorised conditional scope, subject to owner sign-off** — Step 1 and Step 2 approved; Step 3 deliverables produced; Step 3 conditional provider/golden-set/real-source evaluation blocked/pending owner inputs | Step 1/2 reports, Step 2 final `run_checks` exit 0, Step 3 matrix |
| Deferrals/blockers recorded honestly | **Met** | Tracker "Outstanding obligations carried forward"; Step 2 report limitations; Step 3 matrix gaps and blocked/pending rows |
| Final AC matrix and production-readiness checklist approved by owner at Step 3 | **Pending owner sign-off** | This report §3, §5, §7 |
| Production promotion still requires separate authorisation | **Preserved** — production promotion is not approved by this report | §5, §7 |

Implemented deliverable inventory across the programme (evidence in the named reports):

- **Data, audit and approval core + tenant isolation:** PostgreSQL core schema through Alembic head `0014_oidc_sessions`, append-only hash-chained audit with signed anchors, central approval engine with binding/gates/quorum/separation of duties/single-use reauth proofs, fail-closed RLS and least-privilege roles, negative security tests (ITER-003 Steps 2–3).
- **API, identity and sessions:** FastAPI foundation, OIDC authorization-code + PKCE with JWKS validation, persistent single-use login transactions, revocable server-side cookie sessions, CSRF/logout, preserved Bearer auth (ITER-003 Step 3, ITER-005 Step 2).
- **Ingestion, parsers and retrieval/answering:** shared six-stage pipeline with PostgreSQL checkpoints, quarantine/DLQ/reconciliation, local object store, single-document re-index, hybrid retrieval, grounded extractive test-provider answering with citation/claim validation and abstention, raw-content encryption and grant-gated access (ITER-003 Steps 4–5; TD-14 parser libraries pypdf, python-docx, trafilatura+lxml, markdown-it-py, tiktoken integrated in ITER-005 Step 2).
- **Sources, suggestions and evaluation:** fixture source registry with approval-bound lifecycle, suggestions with validated evidence and stale invalidation, separate `rag_eval` database/role evaluation harness with gate results (ITER-003 Step 6).
- **Operations UI and governance:** Streamlit views (17 by Step 2 baseline) with state matrix/action map, approvals, audit export, raw-content grants, quality review, knowledge-base lifecycle, releases/rollback views, retention/config and deletion approval workflows (ITER-003 Step 7, ITER-004 Steps 2/5, ITER-005 Step 1).
- **Observability, detection, incidents, releases:** OTel SDK instrumentation with redaction/bounded queues/gap tracker, Operations API/UI, explicit-policy detection rules/alerts/suppression, incidents/timeline/evidence workbench, release/verification/waiver/rollback foundations (ITER-004 Steps 1–5).
- **Hardening verification and production reference:** OIDC + full-stack PostgreSQL browser smoke, Playwright/axe WCAG 2.2 AA baseline (0 critical / 30 serious contrast nodes), k6 steady/ramp/spike/soak, Toxiproxy failure/kill drills, backup/restore drill, staging Compose + Caddy TLS + SOPS/age template, Kubernetes Kustomize base + Helm chart + ephemeral kind server-side lint, lock-based SBOM + licence/supply-chain/secret checks, final deployment/operational runbooks (ITER-004 Step 6, ITER-005 Step 2).

## 5. Production-readiness recommendation (not production promotion)

| Area | Readiness | Reason |
|---|---|---|
| Core data/API/services (local/integration) | **Ready for local/integration use, with recorded gaps** | Full automated suite latest run 137 passed; RLS/approval/audit negative tests; no production environment exercised |
| Identity and access | **Partial** | Local test IdP and full-stack browser smoke passed; external/corporate IdP verification outstanding; no admin bulk session revocation; Q-016 policy values unresolved |
| Ingestion and parsing | **Partial** | Approved parser libraries integrated and tested; HTML stdlib fallback, DOCX page-count and PDF fidelity limits; no representative production corpus; bulk re-index blocked by approved contracts |
| Retrieval, answering and quality | **Blocked** | Deterministic test provider/embeddings only; no real provider/credentials policy, golden set, thresholds or human-reviewed sets (Q-005, Q-007, Q-010, Q-011) |
| Preloaded real sources | **Blocked** | Fixture-only registry and ingestion; real pins/licences and platform ownership unresolved (Q-012, Q-013); console source status/alert wiring incomplete |
| Evaluation and release gates | **Partial** | Isolated evaluation harness and fail-closed release/verification/waiver/rollback mechanics tested with synthetic data; no provider/golden-set gate results or live deployment verification probes |
| Observability, detection and incidents | **Partial** | SDK/instrumentation, explicit-policy rules, suppression, incidents and evidence bundles implemented/tested; optional stores/dashboards not run; no alert timing/precision/recall evidence; paging provider unresolved |
| Release, rollback and deployment | **Partial** | Release/rollback approval workflows and UI view implemented; no executed bad-version rollback drill/RTO or live promotion; no production cluster/workload startup |
| CI and supply chain | **Blocked** | Hosted CI not executed (no Git repo/remote, `gh` unauthenticated); licence review items and 10 OSV advisories open; no dependency upgrades applied |
| Staging, secrets and deployment config | **Partial/Blocked** | Compose profiles and Caddy config validated, Kustomize/Helm server-linted on ephemeral kind; no full staging build/up, no runtime SOPS decryption, local-CA TLS only, placeholder IdP endpoints |
| Backup and disaster recovery | **Partial** | Logical restore drill passed (94 tables, 8 rows, guard exit 3, cleanup verified); no PITR/offsite/key backup/schedule/object-store backup |
| Production operations readiness | **Not ready** | Outstanding items above plus unresolved Q-001..Q-016 (SLOs, retention, approvers, paging, environments, providers) |

**Recommendation:** the implementation is **not ready for production promotion**. Owner may accept the conditional implementation exit with recorded limitations/outstanding items carried forward, or supply the decisions/inputs in §1 to unblock conditional verification. Any production promotion requires separate explicit owner authorisation after closing the outstanding items and resolving the dependent Q-IDs. No production deployment, dependency upgrade or promotion was performed.

## 6. Security, README and runbook consistency checks (executed 2026-12-28)

| Check | Method | Actual result |
|---|---|---|
| Security controls preserved | Cross-check of Step 1/2 reports, runbooks and latest tests for RLS, least-privilege roles, fail-closed OIDC/session/secret handling, approval binding/gates/quorum/SoD/expiry, single-use reauth, audit chain/anchors, redaction | Controls remain implemented and covered by the final run's 77 unit + 60 integration tests; no control removed or weakened in this pass |
| No secrets in repository artefacts | `.venv/bin/python scripts/check_supply_chain.py --requirements requirements.lock --secret-scan` | 0 findings |
| README consistency | Reviewed top status, local-development, parser note and layout against current repository | Corrected stale "Step 1/awaiting review" status text, "Local development (Step 1 scope)" heading, added parser/supply-chain note, and replaced the Step 1 placeholder layout with the current backend/frontend/deployment/scripts/docs layout |
| Runbook consistency | Checked deployment/operational runbook status lines, referenced paths/commands and carried-forward limitations | Status lines updated to "Final — ITER-005 Step 2 approved 2026-12-28 with limitations carried forward"; commands/paths already validated in Step 2 (Compose config, Caddy validate, Kustomize/Helm render, SBOM/supply-chain checks); outstanding items and Q-001..Q-016 limitations retained |
| AC matrix completeness and traceability | Automated comparison of acceptance criteria register IDs (AC-01..AC-26, AC-46..AC-64) against matrix rows | 45 register IDs = 45 matrix rows, each exactly once; no missing, duplicate or extra AC rows |
| Table and reference integrity | Programmatic pipe-count check for all tables in this report, the matrix, tracker, README and updated runbooks; referenced local paths existence check | All table blocks have consistent column counts; referenced local paths resolve |

Actual checker output (2026-12-28): register AC IDs 45 = matrix rows 45 (0 missing, 0 extra, 0 duplicates; status counts 8 verified-automated / 23 partial / 14 blocked/pending match §3); 0 dangling AC or Q references in the new/modified documents; 0 mixed-column table blocks across the nine added/updated documents; all backtick-referenced local paths resolve; secret-pattern scan 0 findings. The archived planning file `docs/iterations/2026-12-27-iter005-implementation-plan.md` retains its original planning status text; the live tracker (`docs/iteration_tracker.md`) is canonical, consistent with earlier passes.

## 7. Owner sign-off recorded

| Decision | Requested from owner |
|---|---|
| Sign-off item 1 | Accept the Step 3 conditional acceptance and implementation exit review as drafted (8 verified-automated, 23 partial, 14 blocked/pending criteria) or direct corrections |
| Sign-off item 2 | Provide owner-approved decisions/inputs to unblock conditional evaluation (§1: Q-005/Q-007/Q-010/Q-011 provider/golden-set/thresholds; Q-012/Q-013 real sources; Q-001/Q-003 SLO/efficiency) or explicitly confirm they remain pending |
| Sign-off item 3 | Confirm the carried-forward outstanding obligations remain open: hosted CI, licence/OSV review, SOPS runtime, full staging stack, external OIDC verification; confirm no automatic dependency upgrades |
| Sign-off item 4 | Explicitly sign off/close ITER-005 or direct continuation/next iteration; production promotion remains a separate authorisation and is NOT approved |

| Decision | Owner | Date | Outcome / conditions |
|---|---|---|---|
| Sign-off item 1 | Project owner | 2026-12-28 | **Approved** as drafted (8 verified-automated, 23 partial, 14 blocked/pending criteria) — not an unqualified 45-AC acceptance |
| Sign-off item 2 | Project owner | 2026-12-28 | Conditional-evaluation decisions/inputs **not supplied**; provider/golden-set/real-source verification remains blocked/pending (Q-005/Q-007/Q-010/Q-011/Q-012/Q-013; Q-001/Q-003) and carried forward |
| Sign-off item 3 | Project owner | 2026-12-28 | Outstanding obligations remain open and are carried forward beyond ITER-005 closure; no automatic dependency upgrades |
| Sign-off item 4 | Project owner | 2026-12-28 | Step 3 approved and **ITER-005 closed 2026-12-28** by explicit owner decision ("Approve Step 3 and close ITER-005."); production promotion NOT approved; no next iteration started |

Owner decision recorded 2026-12-28 (tracker D-078): Step 3 approved and ITER-005 closed with recorded blocked/pending/partial criteria and carried-forward outstanding obligations; production promotion remains a separate authorisation and is not approved.

## 8. Boundary

Step 3 is approved and **ITER-005 is closed 2026-12-28** by explicit owner decision, with the blocked/pending and partial criteria and outstanding obligations recorded in this report, the 45-AC matrix, the tracker and the Step 2 report carried forward to any future authorised iteration. This approval/closure pass made documentation-only changes (Step 3 report and matrix approval metadata, tracker D-078 and closure status, Step 2 report status, README status, prompt-history record). No code, dependency, migration, Git, destructive cleanup, Hermes skill or production changes were made; no next iteration or Step was started; no automatic dependency upgrade was performed; Q-001..Q-016 remain unresolved.
