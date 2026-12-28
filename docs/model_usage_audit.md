# Model Usage Audit — RAG Pipeline Performance Monitoring System

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Iteration | ITER-001 (record covers the ITER-001 execution and the ITER-001 review-correction pass) |
| Document status | Draft for review |
| Last updated | 2026-12-27 |
| Sources read | `~/.hermes/config.yaml`; `~/.hermes/state.db` (`sessions`, `session_model_usage`, `async_delegations`, read-only); the ITER-001 session transcript |

> Only values that were read from a named local source are recorded below. Anything that could not be verified is marked **unavailable** rather than estimated or inferred. Cost figures marked "estimated" are Hermes Agent's own local estimates, not provider invoices.

## 1. Configured model and provider

Source: `~/.hermes/config.yaml`, file modification time 2026-12-27 17:23:39 IST (i.e. already in place before the ITER-001 session started at 17:28:03 IST).

| Setting | Value |
|---|---|
| `model.default` | `deepseek-flash` |
| `model.provider` | `deepseek` |
| `model.base_url` | `https://api.deepseek.com/v1` |
| `model.aliases.flash` | `deepseek/deepseek-flash` |
| `model.aliases.pro` | `deepseek/deepseek-v4-pro` |
| `delegation.provider` | `deepseek` |
| `delegation.model` | `deepseek-flash` |

The runtime header for the session that produced this document reported the same values: model `deepseek-flash`, provider `deepseek`.

## 2. Actual model and provider used — ITER-001 execution

Source: `~/.hermes/state.db`, tables `sessions` and `session_model_usage`, read with `sqlite3 -readonly` on 2026-12-27 between 17:33 and 17:34 IST.

| Item | Value |
|---|---|
| Session ID | `local-817f64224267cd0ec9d33a61e1d72806d2b7fbc5a8a1edcc42a7d389754f5661` |
| Session title | "Initialize RAG monitoring project docs" |
| Started | 2026-12-27 17:28:03 IST |
| Model | `deepseek-flash` |
| Billing provider | `deepseek` |
| Billing base URL | `https://api.deepseek.com/v1` |
| Billing mode | (empty) |
| Match with configured values | Yes — actual `deepseek-flash` / `deepseek` equals `model.default` / `model.provider` |

`session_model_usage` holds 4 rows for this session (all `deepseek-flash` / `deepseek` / `https://api.deepseek.com/v1`): the main task, `title_generation`, `approval`, and `prompt_suggestion`. No row exists for `deepseek-v4-pro` or any other model, so no ITER-001 model call is attributable to the `pro` alias. `async_delegations` contains 0 rows, so no delegated subagent calls were recorded.

### 2.1 Recorded usage rows

Source: same `session_model_usage` rows. Token columns are as stored by Hermes.

| Task | API calls | Input tokens | Output tokens | Cache read | Cache write | Reasoning | Estimated cost (USD) | Cost status | Cost source |
|---|---|---|---|---|---|---|---|---|---|
| (main task) | 9 | 20,406 | 31,300 | 241,280 | 0 | 3,383 | 0.02256474 | estimated | official_docs_snapshot |
| title_generation | 1 | 431 | 11 | 0 | 0 | 0 | 0.00007125 | (blank) | (none) |
| approval | 1 | 505 | 3 | 0 | 0 | 0 | 0.00007755 | (blank) | (none) |
| prompt_suggestion | 1 | 180 | 156 | 46,080 | 0 | 140 | 0.00025884 | (blank) | (none) |
| **Total** | **12** | **21,522** | **31,470** | **287,360** | **0** | **3,523** | **0.02297238** | — | — |

Session-level counters in `sessions` for the main task row agree: input 20,406, output 31,300, cache read 241,280, cache write 0, reasoning 3,383, `tool_call_count` 8, `message_count` 18.

## 3. Token usage

| Item | Status | Value / reason |
|---|---|---|
| Token usage for ITER-001 | Available (Hermes bookkeeping) | 21,522 input; 31,470 output; 287,360 cache read; 0 cache write; 3,523 reasoning; 12 API calls — see §2.1 |
| Provider-reported token counts | Unavailable | No DeepSeek usage dashboard or billing export is accessible from this environment; Hermes counters were not reconciled against provider records |
| Per-tool-call token attribution | Unavailable | `session_model_usage` aggregates per session + model + provider + task, not per tool call |
| Token usage for the review-correction pass (§6) | Available as a point-in-time snapshot | Session still active at the 17:48:01 IST snapshot; see §6 |

## 4. Cost

| Item | Status | Value / reason |
|---|---|---|
| **Actual cost (provider-billed)** | **Unavailable** | `actual_cost_usd` = 0.0 on every row and `cost_status` is blank or "estimated"; no invoice or billing record is accessible. A stored 0.0 is an absence of data, not a zero charge. |
| Estimated cost, ITER-001 session | Available, unverified estimate | USD 0.02297238 total, sum of the 4 rows in §2.1; main-task row `cost_status` = `estimated`, `cost_source` = `official_docs_snapshot`; the three auxiliary rows have blank cost status. This is Hermes's local estimate, not a confirmed charge. |
| Cost for the review-correction pass | Actual: unavailable; estimate available | Estimated USD 0.11649092 at the 17:48:01 IST snapshot (Hermes local estimate, session still active); `actual_cost_usd` = 0.0, no billing record — see §6 |
| Pricing table / rate basis | Unavailable beyond the `official_docs_snapshot` label | Not independently verified |

## 5. Summary of what is and is not verifiable

| Claim | Verifiable? | Evidence |
|---|---|---|
| Configured model is `deepseek-flash` on provider `deepseek` | Yes | `~/.hermes/config.yaml` |
| ITER-001 ran on `deepseek-flash` / `deepseek` | Yes | `state.db` `sessions` row + 4 `session_model_usage` rows |
| `deepseek-v4-pro` was used during ITER-001 | No — contrary is recorded | No `session_model_usage` row for that model in the ITER-001 session |
| Input/output/cache/reasoning token counts for ITER-001 | Yes, as Hermes counters | `session_model_usage` |
| Provider-confirmed token counts | No | No provider billing/usage access |
| Actual billed cost | No | `actual_cost_usd` unpopulated |
| Estimated cost | Yes, labelled as estimate | `estimated_cost_usd`, cost source `official_docs_snapshot` |
| Delegated/subagent model calls during ITER-001 | None recorded | `async_delegations` = 0 rows |

## 6. Review-correction and follow-up correction session

This session produced the review-correction pass, the NFR-TEST-01 brief-reference fix, the application of FR-UI-01..FR-UI-04 as proposed requirements in `docs/business_requirements.md` §1.20, and the tracker and phase-execution-log entries recording those additions. It was still active when this section was updated, so the figures below are a **point-in-time snapshot**, not final session totals, and they supersede the earlier 17:42:50 IST snapshot previously shown here.

| Item | Value | Source |
|---|---|---|
| Session ID | `local-71cb372ff501680ccefa6e5504bc907fa1e1337c0204ab92156c9384a2074dc1` | `state.db` `sessions` |
| Started | 2026-12-27 17:32:08 IST | `state.db` `sessions` |
| Model / provider | `deepseek-flash` / `deepseek` | `state.db` `sessions`; runtime header |
| Purpose | ITER-001 review corrections (documentation only): provenance corrections, NFR-TEST-01 §6 → §3 citation fix, FR-UI-01..04 proposed requirement additions, tracker and execution-log records | User instructions |
| Snapshot taken | 2026-12-27 17:48:01 IST (session still running) | `date`; `state.db` `session_model_usage` |

Snapshot of `session_model_usage` for this session (all rows `deepseek-flash` / `deepseek` / `https://api.deepseek.com/v1`):

| Task | API calls | Input tokens | Output tokens |
|---|---|---|---|
| (main task) | 76 | 114,079 | 67,950 |
| approval | 8 | 4,045 | 24 |
| background_review | 26 | 41,949 | 24,597 |
| prompt_suggestion | 8 | 4,312 | 232 |
| title_generation | 1 | 421 | 12 |
| **Total** | **119** | **164,806** | **92,815** |

| Item | Status | Value at snapshot |
|---|---|---|
| Cache read tokens | Available | 12,027,008 |
| Cache write tokens | Available | 0 |
| Reasoning tokens | Available | 40,159 |
| Estimated cost | Available, Hermes estimate only | USD 0.11649092 (`cost_status` = `estimated`, `cost_source` = `official_docs_snapshot` on the main-task row; auxiliary rows have blank cost status) |
| Actual billed cost | **Unavailable** | `actual_cost_usd` = 0.0; no provider billing record accessible |
| Provider-confirmed token counts | **Unavailable** | Hermes counters only; not reconciled against DeepSeek records |
| Final session totals | **Unavailable** | Session had not ended at the snapshot time; counters continue to rise with each call |

No `deepseek-v4-pro` rows exist for this session either.

## 7. Open points for the project owner

1. Provider-side usage and billing should be exported from the DeepSeek account for ITER-001 if an audited cost figure is required; this document cannot substitute for it.
2. Cost figures stored with `cost_status` blank on auxiliary rows should be treated as unknown until confirmed.
3. The audit currently covers configured settings and the ITER-001 (and correction) sessions only. If a per-iteration model policy is required, it needs an agreed definition of which tasks must use `deepseek-v4-pro`.

## 8. ITER-006 Step 2 session record (2026-12-28)

| Item | Value | Source |
|---|---|---|
| Purpose | ITER-006 Step 2 — Real External Data Sources: implementation, local environment setup, real-source ingestion, verification and closure | User instruction |
| Model / provider | `deepseek-flash` / `deepseek` | Runtime header for this session |
| Delegated/subagent model calls | None performed in this pass (no `delegate_task` calls) | Session tool history |
| `deepseek-v4-pro` usage | None recorded in this pass | Session tool history |
| Token counts / billed cost | Not captured in this documentation update; no provider-confirmed token or billing export was obtained | Hermes counters only, not exported here |

No production model/provider choice is approved by this record; deterministic test embeddings and the deterministic test answering provider remain local test fixtures only (Q-005/Q-011 unresolved).

## 9. ITER-006 Step 3 and final documentation session record (2026-12-28)

Snapshot of `session_model_usage` for this session (`local-a1976b0a747519e18b6aefa61827946db8842a674e1c56f3420daf881864e699`, "Finalize ITER-006 RAG pipeline monitoring"; started 2026-12-28 20:49:47 IST, last activity 2026-12-28 21:17:59 IST at snapshot time). All rows are `deepseek-flash` / `deepseek` / `https://api.deepseek.com/v1`.

| Task | API calls | Input tokens | Output tokens | Cache read tokens | Reasoning tokens | Estimated cost (USD) |
|---|---:|---:|---:|---:|---:|---:|
| (main task) | 159 | 257,224 | 116,881 | 35,565,056 | 50,264 | 0.215407368 (`cost_status` = `estimated`, `cost_source` = `official_docs_snapshot`) |
| title_generation | 2 | 561 | 23 | 128 | 0 | 0.000098334 |
| approval | 39 | 20,168 | 117 | 3,072 | 0 | 0.003104616 |
| prompt_suggestion | 1 | 301 | 7 | 355,584 | 0 | 0.001116102 |
| background_review | 7 | 50,141 | 12,180 | 2,709,504 | 6,366 | 0.022957662 |
| **Total (rows above)** | **208** | **328,395** | **129,208** | **38,633,344** | **56,630** | **0.242684082** (Hermes estimate) |

| Item | Status | Value at snapshot |
|---|---|---|
| Cache write tokens | Available | 0 |
| Actual billed cost | **Unavailable** | `actual_cost_usd` null/0.0; no provider billing record accessible |
| Provider-confirmed token counts | **Unavailable** | Hermes counters only; not reconciled against DeepSeek records |
| Delegated/subagent model calls | None performed in this session | `async_delegations` parent rows 0; child sessions 0 |
| `deepseek-v4-pro` usage | None recorded in this session | Session tool history and `session_model_usage` rows |
| Final session totals | **Unavailable** | Session not ended at snapshot time; counters continue to rise with the final documentation pass |

| Item | Value | Source |
|---|---|---|
| Purpose | ITER-006 Step 3 — evaluation dataset integration, evaluation execution/reporting, live application validation, final test execution and final documentation (D-102) | User instructions |
| Model / provider | `deepseek-flash` / `deepseek` | Runtime header and state snapshot |
| Model selection rule | No `deepseek-v4-pro` call was made; routine implementation, verification and documentation tasks only | Session tool history |
| Token counts / billed cost | Hermes counters only (table above); no provider-confirmed token or billing export obtained | `session_model_usage` read-only snapshot |

No production model/provider choice is approved by this record; deterministic test embeddings and the deterministic test answering provider remain local test fixtures only (Q-005/Q-011 unresolved). Step 3 evaluation scores are properties of those local fixtures and are not production-provider quality evidence.
