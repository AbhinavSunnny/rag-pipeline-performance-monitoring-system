# Prompt History — ITER-002 — Step 2 Data Model: Revision 0.5 (approval target references resolved)

| Field | Value |
|---|---|
| Project | Project 08 — RAG Pipeline Performance Monitoring System |
| Record | ITER-002 / 2026-12-27-06 |
| Iteration / step | ITER-002 — Step 2 (Data Model), revision 0.5 — awaiting owner approval |
| Date | 2026-12-27 |
| Status | Executed — approval target references resolved; Step 2 NOT marked complete; DM-01..DM-16 not approved |
| Prompt source | `~/.hermes/pastes/paste_23_184821.txt` (verbatim, 1800 characters) |

## Prompt (verbatim)

````text
**PROJECT 08 — ITER-002 STEP 2 — REVISION 0.5: RESOLVE APPROVAL TARGET REFERENCES**

The revision 0.4 audit identified two unresolved approval target types.

Make only the following corrections:

1. `raw_content_grant_scope`
   - Replace this invalid target type with the existing `raw_content_grant` entity.
   - Preserve APR-06 approval requirements.
   - Ensure the approval request and grant reference each other consistently without circular creation dependencies.

2. `corpus_policy`
   - Inspect `source_registry_change`, its `change_type`, approval requirements, and FR-SRC-11 / AC-59.
   - Prefer using the existing `source_registry_change` entity with `change_type='corpus_boundary'` if it adequately represents the approval target.
   - If this cannot safely represent the target, explain why and propose the smallest required entity addition.
   - Do not silently invent a new entity or weaken approval requirements.

3. Verify that every value in the polymorphic `approval_request.target_type` list resolves to an actual entity or a documented, validated target mechanism.

4. Preserve all existing human-approval requirements, approval quorum, separation of duties, binding checks and audit requirements.

**Strict restrictions**
- Do not approve DM-01..DM-16.
- Do not start Step 3.
- Do not modify requirements, acceptance criteria or Step 1 architecture.
- Do not modify Hermes skills, references, settings or unrelated files.
- Do not perform curator/self-improvement edits.
- No code, DDL, migrations, installations, downloads, Git commits or pushes.

Update the data-model document to revision 0.5, tracker, phase execution log and a new prompt-history record.

Validate all target references and report exact files changed, remaining gaps and test results. Stop for owner review.
````

## Outcome

### Change made (0.4 → 0.5)

Narrow correction in `docs/architecture/2026-12-27-iter002-step2-data-model.md` resolving the two invalid approval target types identified by the rev 0.4 audit.

### 1. `raw_content_grant_scope` → `raw_content_grant`

- Removed `raw_content_grant_scope` from the `approval_request.target_type` closed list; added `raw_content_grant`.
- Extended the existing entity row: `approval_id` FK NOT NULL, `state` (requested/active/expired/revoked/rejected), `created_at`.
- Binding: `approval_id` references an `approval_request` with `action_type='raw_content_access'`, `target_type='raw_content_grant'`, `target_id=grant_id`.
- APR-06 preserved: grant is `active` only when the linked request is approved; no access before activation; `expires_at` mandatory; access events audited.
- Non-circular creation: §18 rule — allocate the `approval_request` first with the pre-allocated opaque `grant_id` in `target_id`, then insert the grant row referencing the request via `approval_id`; target existence validated before approval/execution.

### 2. `corpus_policy` → `source_registry_change` (`change_type='corpus_boundary'`)

- Inspected `source_registry_change` (change_id PK, source_id nullable, change_type includes `corpus_boundary`, before/after digests, requested_by, approval_id FK APR-03, changed_at, note) and FR-SRC-11 / AC-59 references.
- The existing entity adequately represents the approval target; no new entity invented, no approval requirement weakened.
- Extended row: `approval_id` NOT NULL, `state` (pending_approval/approved/applied/rejected/expired/withdrawn/invalidated), `effective_at`, `applied_at`.
- Constraint: approval target for registry changes including `corpus_boundary` (`approval_request.target_type='source_registry_change'`, `target_id=change_id`); `state='applied'` only when linked request approved; no registry mutation without a row; governance ownership of platform-source changes remains Q-013.
- Removed `corpus_policy` from the target_type closed list; `source_registry_change` was already listed and is retained once.

### 3. Target list resolution (verified)

Final `approval_request.target_type` list: release, rollback_record, config_change, source, alert_suppression, raw_content_grant, document, source_registry_change — every value resolves to a defined entity row in the document.

### 4. Preservation

§12.2/§12.3 approval gate, quorum, distinct approvers, SoD, reauthentication, expiry/invalidation, binding checks, audit requirements (§13), R-19/I-30 config_change rules are unchanged. AD-01..AD-10, requirements and acceptance criteria untouched. DM-01..DM-16 remain proposed, not approved.

### Added constraints / invariants / enumerations

- R-20 (§17): every target_type resolves; self-referencing targets exist before approval; `raw_content_grant.state='active'` requires approved APR-06 request; `source_registry_change.state='applied'` requires approved request; corpus_boundary changes target `source_registry_change`.
- I-31 (§19): target resolution and non-circular creation via pre-allocated ids; grants/registry changes effective only under approved request.
- §20.13 approval-target states.
- §18 new bullet "Approval target resolution (revision 0.5)".
- Integrity job recomputes R-01..R-20; §24 wording and §25 status updated; header revision/status 0.5.

### Validation results (read-only, after editing)

- `raw_content_grant_scope` and `corpus_policy` no longer appear in the target_type closed list; remaining occurrences are narrative revision-history/status notes only (lines 8, 34, 35, 597, 598).
- Every target_type value resolves: release, rollback_record, config_change, source, alert_suppression, raw_content_grant, document, source_registry_change all have entity definitions.
- Entity count 99, 0 duplicate definitions, `config_change` still defined once; 0 dangling FR or AC references; all 45 AC IDs cited; R rows R-01..R-20 = 20; I rows I-01..I-31 = 31; DM rows 16.
- Markdown tables in the data-model document well-formed; doc_checks on the seven root docs: 45 AC IDs, 0 dangling, 0 whole-row [preserved]; the pre-existing phase_execution_log.md line 118 mixed-column warning (Entry 002.3, unescaped pipe in regex) remains and is out of scope.

### Files changed

- `docs/architecture/2026-12-27-iter002-step2-data-model.md` (revision 0.5)
- `docs/iteration_tracker.md` (D-021; step approvals, roadmap, status row, change log v0.14)
- `docs/phase_execution_log.md` (Entry 010)
- New: `docs/prompt_history/ITER-002/2026-12-27-06-step2-approval-target-references-0-5.md`

### Remaining gaps / open items

- Q-013 (platform-source registry change ownership), Q-014 (truncated Step 2 prompt), Q-015 (retention/legal hold), Q-016 (approval policy defaults) remain open; Q-001..Q-012 unchanged.
- DM-01..DM-16 not approved; Step 2 awaiting owner approval — revision 0.5.
- Pre-existing malformed table row in phase log Entry 002.3 remains unfixed (out of scope).

### Restrictions followed

No code, DDL, migrations, installations, downloads, Git operations, commits or pushes; no requirements, acceptance criteria or Step 1 architecture changes; no Hermes skill/reference/setting edits by this task; no Step 3 work; no unrelated project files modified.
