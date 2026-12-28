# ITER-005 Implementation Plan — Production-Readiness Closure and Operational Completion

| Field | Value |
|---|---|
| Iteration | ITER-005 (planning only; no implementation authorised) |
| Status | **Approved — 2026-12-27** by owner ("Approve the revised plan and begin Step 1 only."); **Step 1 approved 2026-12-27**; **Step 2 in progress — installs/pulls and Git operations authorised 2026-12-27 by owner; implementation not yet started**; Step 3 not authorised |
| Revision | 0.2 (2026-12-27) — consolidated the seven proposed steps into three integrated gated steps; deliverables, security controls and tests unchanged; initial plan 0.1 |
| Prior state | ITER-004 approved and closed 2026-12-27 by owner decision with blocked/deferred items recorded; production promotion not approved; Q-001..Q-016 unresolved (Q-017 resolved via AM-01) |
| Basis | ITER-004 closure report (`docs/operations/2026-12-27-iter004-step7-final-acceptance-review.md`), approved architecture requirements/contracts, and recorded deferrals; no open question is answered by this plan |

## 1. Objective

Close the operational, verification and production-readiness gaps recorded at ITER-004 closure so the platform can move toward a separately authorised production-promotion decision. Work remains local/integration-staging capable and uses approved architecture/contracts only; unresolved providers, real sources, SLOs, retention values and credentials remain unresolved and no values are invented.

## 2. Proposed scope

In scope (consolidated into three integrated gated steps below; subject to per-step authorisation and explicit install approval where tooling is absent):

1. Complete release/rollback operational workflow gaps: release and rollback UI views, rollback approval request/creation-to-application flow, production release approval creation path, and live verification probe wiring where approved.
2. Complete governance/configuration APIs: broader configuration/retention change APIs with APR-03-bound approval/apply where contract permits, and approval-bound delete/bulk re-index operations (APR-05).
3. Complete UI/identity/accessibility verification: OIDC authorization-code login against a local test IdP (or owner-approved equivalent), Playwright + axe-core WCAG 2.2 AA baseline, and PostgreSQL-backed full-stack browser smoke.
4. Complete hardening verification: execute k6 steady/ramp/spike/soak and Toxiproxy/failure/kill drills (requires approved k6/Toxiproxy installation), scheduled backup/restore drill verification, and staging/integration Compose profile with TLS/SOPS-or-approved-secret approach and server-side kubectl/helm lint.
5. Complete CI/supply-chain execution: hosted CI run (requires Git/remote authorisation), dependency/licence review with approved parser additions, SBOM publication and operational runbook finalisation.
6. Conditional provider/golden-set/real-source verification only if the owner resolves the applicable questions; otherwise record those ACs as pending/blocked.
7. Final AC verification and implementation exit review, followed by explicit owner closure; production promotion remains a separate decision.

Out of scope: live production deployment/cloud provisioning; production credentials/data; inventing values for Q-001..Q-016; changing approved requirements, ACs, architecture, data model, API/UI contracts or technology selections without an approved amendment; Git commits/pushes unless separately authorised; cleanup/pruning; ITER-006+.

## 3. Prerequisites and open questions mapped to steps

| Open questions | Affected step | Handling without an answer |
|---|---|---|
| Q-001, Q-003 | Step 1 (SLO/efficiency display and thresholds) | Keep status unconfigured/unknown with reason; no thresholds or efficiency percentage invented |
| Q-004, Q-006, Q-008, Q-009, Q-014, Q-015, Q-016 | Cross-cutting (environments, retention/approvers/auth policy) | Implement contract mechanisms only; require caller-supplied policy/expiry values; leave unresolved defaults absent; keep questions visible |
| Q-005, Q-007, Q-010, Q-011 | Step 3 (conditional provider/golden-set/quality) | Keep adapter/evaluation fixtures local; no real provider/key/golden set/threshold assumed; Step 3 conditional and may be recorded blocked |
| Q-012, Q-013 | Step 3 (conditional real source ingestion/licences) | Fixtures only; no real source pins/licences downloaded or verified |

## 4. Gated steps

| Step | Integrated deliverable / work (all prior deliverables, security controls and tests retained) | Verification gate | Exit |
|---|---|---|---|
| 1 | Release, governance and operational workflow closure: release and rollback UI views; rollback approval request/creation-to-application flow; production release approval creation path; live verification probe wiring where approved; broader configuration/retention change APIs with APR-03-bound approval/apply where contract permits; approval-bound delete/bulk re-index operations (APR-05) with UI integration. Security controls include existing capability/scope checks, approval binding/gates/quorum/expiry, RLS/least privilege and approval-bound negative paths. | Targeted API/UI/approval integration tests; targeted negative approval/RLS/privilege tests; OpenAPI regenerated; browser smoke if installed | Owner approves Step 1 before Step 2 |
| 2 | Hardening, identity, accessibility, deployment and CI verification: OIDC authorization-code login (owner-approved local IdP/test policy); Playwright + axe-core WCAG 2.2 AA baseline; PostgreSQL-backed full-stack browser smoke; k6 steady/ramp/spike/soak execution; Toxiproxy/failure/kill drills; backup/restore drill verification; staging/integration Compose profile with TLS/SOPS-or-approved-secret approach; server-side kubectl/helm lint; hosted CI execution; supply-chain/licence review; SBOM publication; approved parser dependency additions; operational runbook finalisation. Requires explicit install/pull and Git/remote authorisation; security controls and negative tests for auth/session/secret handling remain mandatory; no fabricated drill passes or vulnerability findings. | Targeted drill outputs/baselines recorded; targeted a11y/browser/auth E2E; targeted manifest/kustomize/Compose checks; CI run evidence or explicit recorded blockage; vulnerability/licence report with no invented findings | Owner approves Step 2 before Step 3 |
| 3 | Conditional acceptance and exit closure: provider/golden-set/real-source verification only if the owner supplies decisions/credentials policy; otherwise record those ACs as blocked/pending; complete final 45-AC verification report, traceability/AC evidence matrix, implementation exit review and production-readiness recommendation (not production promotion); security/README/runbook consistency checks; owner sign-off required. | Only owner-supplied values/credentials policy; otherwise blocked/pending matrix; no AC claimed passed without executed evidence | Owner closes ITER-005 or directs continuation; production promotion remains separate authorisation |

## 5. AC verification subset and deferrals

- Target: close deferred operational/governance/UI/hardening AC evidence from ITER-004 Steps 5–7 and verify full AC matrix at Step 3.
- Explicitly deferred/blocked until owner decisions or install approvals: provider/golden-set/real-source/SLO ACs (Q-001/Q-003/Q-005/Q-007/Q-010/Q-011/Q-012/Q-013); Playwright/axe-core/OIDC/full-stack until install approval; k6/Toxiproxy until install approval; hosted CI until Git/remote authorisation.
- No AC is claimed passed without executed evidence; fixtures remain labelled fixtures.

## 6. Exit criteria, risks and owner decisions requested

Exit criteria: all three authorised steps implemented with targeted verification evidence; deferrals/blockers recorded honestly; final AC matrix and production-readiness checklist approved by owner at Step 3; production promotion still requires separate authorisation.

Risks: security/approval workflow changes require careful RLS/binding tests; installing k6/Toxiproxy/Playwright/OIDC IdP may add footprint and needs explicit consent; hosted CI requires repository authorisation; unresolved Qs may leave ACs blocked.

Owner decisions requested:
1. Approve this ITER-005 plan (or amend scope/step order).
2. Authorise Step 1 only after plan approval; each later step gate remains separate.
3. Decide/authorise installations and pulls needed for Step 2 (Playwright/axe-core, k6, Toxiproxy, optional IdP) and any parser dependency changes; none are installed by this plan.
4. Provide or explicitly defer Q-001..Q-013 where Steps 1–3 depend on them.
5. Confirm whether hosted CI/Git authorisation is granted for Step 2 (otherwise defer recorded).

## 7. Boundary

Planning only. No application code, DDL/migrations, tests, Compose/Docker/CI changes, installs/downloads, destructive operations, Git operations or Step 1 implementation occurred in this pass. Stop for owner approval of the plan.
