# Prompt History — ITER-002 — Step 2 Data Model: Revision 0.4 (restored `config_change` entity)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Record | ITER-002 / 2026-12-27-05 |
| Iteration / step | ITER-002 — Step 2 (Data Model), revision 0.4 — awaiting owner approval |
| Date | 2026-12-27 |
| Status | Executed — narrow restoration of `config_change`; Step 2 NOT marked complete; DM-01..DM-16 not approved |
| Prompt source | `~/.hermes/pastes/paste_21_184346.txt` (verbatim, 2504 characters) |

## Prompt (verbatim)

````text
**PROJECT 08 — ITER-002 STEP 2 — REVISION 0.4: RESTORE MISSING `config_change` ENTITY**

The revision 0.3 audit identified that `config_change` has references in the data model but no entity definition. It was defined in revision 0.2 under Section 11.

Please correct this narrowly and safely.

**1. Inspect before editing**
- Read the complete current revision 0.3 data-model document.
- Inspect revision 0.2 and the available change history or prompt records to recover the original `config_change` definition.
- Identify every current reference to `config_change` and the relationships it must support.

**2. Apply the correction**
- Restore a complete, consistent `config_change` entity definition in the appropriate section.
- Preserve the original intended fields and relationships wherever they remain valid.
- Ensure its relationship with `approval_request`, approval decisions, target objects and audit records is consistent with the current revision 0.3 model.
- Ensure consequential configuration changes cannot execute without the required human approval.
- Do not introduce an automated approval bypass.
- Add or correct relevant integrity constraints and invariants.

**3. Strict scope**
- Do not modify `corpus_policy` or `raw_content_grant_scope` in this task.
- Do not change the approved owner decisions, architecture, requirements or acceptance criteria.
- Do not begin Step 3.
- Do not write application code, SQL migrations or DDL.
- Do not install dependencies, download files, initialize Git, commit or push.
- Do not modify Hermes skills, references, settings or unrelated projects.
- Do not perform self-improvement or curator edits.

**4. Documentation and validation**
- Update the data-model revision to 0.4.
- Update the iteration tracker and phase execution log.
- Create a prompt-history record containing this prompt and the outcome.
- Verify all `config_change` references resolve to the restored definition.
- Check entity counts, duplicate definitions, relationships, constraints and document consistency.
- Report any remaining issues rather than silently changing unrelated entities.

**5. Stop for owner review**

Return:
- Exact files changed.
- The restored `config_change` entity definition.
- Its relationships and integrity constraints.
- Validation results.
- Any remaining unresolved references.
- Confirmation that no files outside the authorized Project 08 documentation scope were changed.

Mark Step 2 as awaiting owner approval. Do not proceed to Step 3.
````

## Outcome

### Change made (0.3 → 0.4)

Restored the missing `config_change` entity as new section §12.5 of `docs/architecture/2026-12-27-iter002-step2-data-model.md`. Recovered the intended definition from the revision 0.2 text (archived read of the 0.2 document, §11): `change_id`, `tenant_id`, `config_key`, `old_digest`, `new_digest`, `changed_by`, `approved_by`/`approval_id`, `effective_at`, `created_at`, rule "Consequential config changes require an approved APR-03 request (FR-SEC-03, AC-21)".

### Restored entity (final 0.4 wording)

**config_change** — Versioned configuration change with approval reference (restored from revision 0.2 §11; fields aligned to 0.3):
`change_id` PK, `tenant_id` FK, `scope_type` (tenant/knowledge_base/source), `scope_id`, `config_key`, `config_version_id` FK nullable, `old_digest`, `new_digest`, `changed_by` FK, `approval_id` FK NOT NULL, `environment` nullable, `effective_at`, `state` (pending_approval/approved/applied/failed/rejected/expired/withdrawn/invalidated), `applied_at`, `applied_by` FK nullable, `application_error`, `correlation_id`, `created_at`.
Constraints: `old_digest ≠ new_digest`; `approval_id` must reference an `approval_request` with `action_type='config_change'`, `target_type='config_change'`, `target_id=change_id`, matching environment and unchanged `binding_digest`; `state='applied'` only from an approved request; `applied_at`/`applied_by` set only on application; application writes an `audit_event` (R-19, I-30).

### Relationships

- `config_change.tenant_id → tenant`
- `config_change.approval_id → approval_request` (same tenant, action_type config_change, target_type config_change, target_id = change_id, environment match, binding_digest unchanged); approval must satisfy §12.3 quorum, distinct approvers, role/capability scope, SoD, reauthentication, not expired/invalidated; no self-approval; no execution path otherwise
- `scope_type/scope_id → tenant | knowledge_base | source` (tenant-consistent; source scope rules R-02..R-04 apply)
- `config_version_id → config_version` (where a config version is activated)
- `changed_by` (requester) and `applied_by` → `actor`
- application emits `audit_event` (`before_ref`/`after_ref` digests, `approval_id`); evidence may cite via `evidence_item.item_type='config_change'`; retention-policy change references `retention_policy.approval_id`
- Automated validation results attach via `approval_gate`; they are required where bound but never authorise application — no automatic or emergency bypass in the model

### Constraints, invariants and enumerations added

- Rule R-19 in §17 (approval binding, applied-state guard, digest difference); integrity job recomputes R-01..R-19
- Invariant I-30 in §19 (no application without approved bound request; automated checks alone never authorise; applied changes audited)
- State enumeration §20.12 (configuration change states)
- Entity map §3 updated (`approval_request ─┬─ approval_decision / config_change`)
- §12 heading retitled "Releases, approval gate, configuration changes and rollback"; §24 wording and §25 status updated
- Traceability §22.1 FR-SEC row now lists config_change (AC-21 already lists config_change)
- Revision history §2 added 0.4 row; header revision/status/basis updated to 0.4 and D-011..D-020

### Validation results (read-only checks after editing)

- `config_change` defined once (entity row present; no duplicate definitions); every current `config_change` reference resolves: capability `approve.config_change`, suggestion staleness invalidation wording, `approval_request.action_type`, `evidence_item.item_type`, target_type list §18, AC-21 row, R-19 and I-30
- 0 dangling FR/AC references; all 45 AC IDs cited; FR citation count preserved
- Entity count increased by 1 (98 → 99 entity rows, config_change defined once) with no duplicate entity names; markdown tables in the data-model document well-formed; doc_checks on the seven root docs: 45 AC IDs defined, 0 dangling, 0 whole-row [preserved]. Pre-existing issue noted, not fixed (out of scope): `docs/phase_execution_log.md` line 122 (Entry 002.3) has an unescaped pipe inside an inline regex, so that old table reports mixed column counts (4 vs 5); Entry 009 rows are unaffected (3 pipes each)
- `corpus_policy` and `raw_content_grant_scope` remain unresolved references (not modified, out of scope)
- Status line: "Awaiting owner approval — revision 0.4. DM-01..DM-16 not approved. Step 2 not complete. Step 3 not started."

### Files changed

- `docs/architecture/2026-12-27-iter002-step2-data-model.md` (revision 0.4)
- `docs/iteration_tracker.md` (D-020, step row, roadmap, status row, change log v0.13)
- `docs/phase_execution_log.md` (Entry 009)
- New: `docs/prompt_history/ITER-002/2026-12-27-05-step2-config-change-restored-0-4.md`

### Restrictions followed

No application code, no SQL DDL or migrations, no dependencies, no downloads, no Git, no commit or push; no Hermes skills, references, settings or curator edits; no unrelated project files; Step 3 not started; approved owner decisions, architecture, requirements and acceptance criteria unchanged; `corpus_policy` and `raw_content_grant_scope` untouched.
