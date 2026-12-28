# ITER-006 Step 2 — Local frontend/backend functional check (2026-12-28)

| Field | Value |
|---|---|
| Environment | Local macOS; `configs/local.env` local-only; PostgreSQL 17/pgvector + Valkey 8 via `deployment/compose.yaml` (127.0.0.1:5433 / 6380); backend 127.0.0.1:8010; local OIDC test IdP 127.0.0.1:8765; Streamlit frontend 127.0.0.1:8510 |
| Backend health | `GET http://127.0.0.1:8010/health` → `{"status":"ok"}`; `GET /ready` → `{"status":"ready"}` |
| Frontend health | `GET http://127.0.0.1:8510/_stcore/health` → `ok` |
| UI check | Headless Chromium loaded the Streamlit app, signed in through the local dev OIDC IdP (server-side session flow) as `actor_iter006_owner` / tenant `tenant_iter006_dev` / role `tenant_admin`; Overview showed backend health/readiness and `/api/v1/me`; the Sources view rendered all five registry entries with sync controls and the approval-bound registry-change form. |
| Scope limits | Local test IdP only; deterministic test embeddings/provider and test-fixture retrieval thresholds only (not Q-010/Q-005/Q-011 approvals); no production/staging validation; no file upload re-driven in this check (Step 1 evidence remains). |
