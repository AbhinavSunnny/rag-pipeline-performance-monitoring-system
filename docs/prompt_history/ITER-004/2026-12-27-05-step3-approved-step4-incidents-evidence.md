# 2026-12-27 — Step 3 approved; Step 4 incidents and evidence workbench implemented

Owner instruction: "Approve Step 3 and begin Step 4 only."

Actions:
- Recorded Step 3 approval/completion 2026-12-27; Step 4 started only.
- Added migration 0009_incidents_evidence: incident, incident_alert, incident_service, incident_timeline_event, incident_annotation, corrective_action, evidence_export; RLS/grants; append-only/immutability/export guards; extended evidence validation reference types; DB-computed manifest digest; head revision updated.
- Added backend/api/step4_routes.py with incident list/create/detail, annotations, corrective actions create/update, evidence bundle create/detail/items/validate/export; reused existing evidence validate/GET routes to remove duplicate operation IDs and added exports to evidence-bundle view.
- Added Incidents & evidence Streamlit view with Plotly timeline; 17 views; updated API client, state matrix and action map; OpenAPI 96 paths.
- Added Step 4 integration test; fixed manifest digest to run inside DB validation function; restored least-privilege execute grant on validate function (rag_app denied, writer allowed); fixed evidence add-item lock/privilege issue.
- Final `scripts/run_checks.sh --integration`: ruff check passed; format 147 files; mypy 58 files; unit 44 passed; integration 46 passed. Earlier full run hit existing 1-second waiver-expiry timing flake; targeted and final full runs passed.
- Recorded gaps: alert-triggered DB deferred check API-only, no alert-to-incident automation, no incident close transition, raw export full approval E2E not run, raw export metadata-only payload, Step 4 browser smoke/Playwright/axe/OIDC/full-stack gaps, Q-001..Q-016 unresolved.
- Step 4 awaiting owner approval; Steps 5–7 not started; no cleanup/Git/unrelated changes.
