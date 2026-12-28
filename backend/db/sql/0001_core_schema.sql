-- ITER-003 Step 2: core schema for approved data model revision 0.6.
-- Scope: tenancy/roles/access, sources, documents/versions/chunks/indexes,
-- jobs/workflows/idempotency, releases/waivers, approvals/evidence/audit,
-- configuration changes, and RLS/role foundation.
-- Core domain entities deferred beyond Step 2 are added by later authorised steps.

CREATE TABLE tenant (
    tenant_id text PRIMARY KEY,
    name text NOT NULL,
    status text NOT NULL DEFAULT 'active',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE actor (
    actor_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    actor_type text NOT NULL CHECK (actor_type IN ('person', 'service')),
    display_name text NOT NULL,
    status text NOT NULL DEFAULT 'active',
    external_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, external_id)
);

CREATE TABLE role (
    role_code text PRIMARY KEY CHECK (role_code IN ('tenant_admin', 'kb_admin', 'contributor', 'viewer', 'auditor')),
    display_name text NOT NULL,
    description text,
    scope_types jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE capability (
    capability_code text PRIMARY KEY,
    description text,
    category text NOT NULL CHECK (category IN ('approval', 'execution', 'governance', 'access')),
    configurable boolean NOT NULL DEFAULT true,
    approval_action_type text
);

CREATE TABLE role_capability (
    role_code text NOT NULL REFERENCES role(role_code),
    capability_code text NOT NULL REFERENCES capability(capability_code),
    granted_by text,
    granted_at timestamptz NOT NULL DEFAULT now(),
    effective_from timestamptz,
    expires_at timestamptz,
    PRIMARY KEY (role_code, capability_code)
);

CREATE TABLE actor_role (
    actor_id text NOT NULL REFERENCES actor(actor_id),
    role_code text NOT NULL REFERENCES role(role_code),
    scope_type text NOT NULL CHECK (scope_type IN ('tenant', 'knowledge_base', 'source')),
    scope_id text NOT NULL,
    granted_by text,
    granted_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz,
    PRIMARY KEY (actor_id, role_code, scope_type, scope_id)
);

CREATE TABLE actor_capability (
    actor_id text NOT NULL REFERENCES actor(actor_id),
    capability_code text NOT NULL REFERENCES capability(capability_code),
    scope_type text NOT NULL CHECK (scope_type IN ('tenant', 'knowledge_base', 'source')),
    scope_id text NOT NULL,
    granted_by text,
    approval_id text,
    granted_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    revoked_at timestamptz,
    PRIMARY KEY (actor_id, capability_code, scope_type, scope_id)
);

CREATE TABLE knowledge_base (
    kb_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    name text NOT NULL,
    data_classification text NOT NULL CHECK (data_classification IN ('production', 'evaluation', 'test')),
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by text,
    UNIQUE (tenant_id, name)
);

CREATE TABLE kb_access_grant (
    grant_id text PRIMARY KEY,
    kb_id text NOT NULL REFERENCES knowledge_base(kb_id),
    subject_type text NOT NULL CHECK (subject_type IN ('role', 'actor')),
    subject_id text NOT NULL,
    permission text NOT NULL CHECK (permission IN ('read', 'write', 'admin')),
    granted_by text,
    granted_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz
);

CREATE UNIQUE INDEX kb_access_grant_active_uq ON kb_access_grant
    (kb_id, subject_type, subject_id, permission);

CREATE TABLE stored_object (
    object_key text PRIMARY KEY,
    scope text NOT NULL CHECK (scope IN ('platform', 'tenant')),
    tenant_id text REFERENCES tenant(tenant_id),
    digest_alg text NOT NULL DEFAULT 'sha256' CHECK (digest_alg = 'sha256'),
    digest text NOT NULL,
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    content_type text,
    encryption_policy text NOT NULL DEFAULT 'required_at_rest',
    encryption_key_id text NOT NULL,
    encryption_key_version text NOT NULL,
    digest_verified_at timestamptz,
    legal_hold boolean NOT NULL DEFAULT false,
    legal_hold_reason text,
    retention_class text,
    gc_state text NOT NULL DEFAULT 'active' CHECK (gc_state IN ('active', 'pending_gc')),
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by text,
    deletion_requested_at timestamptz,
    deletion_requested_by text,
    purge_approval_id text,
    CHECK ((scope = 'tenant' AND tenant_id IS NOT NULL) OR (scope = 'platform' AND tenant_id IS NULL))
);

CREATE TABLE source (
    source_id text PRIMARY KEY,
    scope text NOT NULL CHECK (scope IN ('platform', 'tenant')),
    tenant_id text REFERENCES tenant(tenant_id),
    name text NOT NULL,
    publisher text,
    owner_actor_id text REFERENCES actor(actor_id),
    canonical_location text NOT NULL,
    update_cadence text,
    staleness_tolerance_seconds integer CHECK (staleness_tolerance_seconds IS NULL OR staleness_tolerance_seconds > 0),
    last_checked_at timestamptz,
    next_check_at timestamptz,
    pinned_policy text NOT NULL DEFAULT 'hold' CHECK (pinned_policy IN ('hold', 'follow')),
    licence_spdx text,
    licence_reference text,
    licence_verified_at timestamptz,
    licence_verified_by text,
    allowed_use_note text,
    enabled boolean NOT NULL DEFAULT false,
    status text NOT NULL DEFAULT 'pending_verification'
        CHECK (status IN ('pending_verification', 'verified', 'indexed', 'stale', 'failed', 'disabled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((scope = 'tenant' AND tenant_id IS NOT NULL) OR (scope = 'platform' AND tenant_id IS NULL)),
    CHECK (NOT enabled OR (licence_spdx IS NOT NULL AND licence_spdx <> '' AND status IN ('verified', 'indexed')))
);

CREATE UNIQUE INDEX source_name_scope_uq ON source (scope, COALESCE(tenant_id, ''), name);

CREATE TABLE source_version (
    source_version_id text PRIMARY KEY,
    source_id text NOT NULL REFERENCES source(source_id),
    version_label text NOT NULL,
    commit_sha text,
    snapshot_date date,
    verification_state text NOT NULL DEFAULT 'pending'
        CHECK (verification_state IN ('pending', 'verified', 'failed')),
    verified_by text,
    verified_at timestamptz,
    licence_snapshot text,
    UNIQUE (source_id, version_label, commit_sha)
);

CREATE TABLE artifact (
    artifact_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    artifact_type text NOT NULL,
    name text NOT NULL,
    version_label text NOT NULL,
    digest text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by text,
    parent_artifact_id text REFERENCES artifact(artifact_id),
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (tenant_id, artifact_type, name, version_label, digest)
);

CREATE TABLE config_version (
    config_version_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    config_type text NOT NULL CHECK (config_type IN ('chunking', 'embedding', 'retrieval')),
    version_no integer NOT NULL CHECK (version_no >= 1),
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    digest text NOT NULL,
    created_by text,
    approved_by text,
    approved_at timestamptz,
    effective_at timestamptz,
    supersedes_config_version_id text REFERENCES config_version(config_version_id),
    UNIQUE (tenant_id, config_type, version_no)
);

CREATE TABLE source_page (
    page_id text PRIMARY KEY,
    source_id text NOT NULL REFERENCES source(source_id),
    canonical_url text NOT NULL,
    title text,
    first_seen_snapshot_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_id, canonical_url)
);

-- Jobs/workflows are created before snapshots to avoid circular creation.
CREATE TABLE workflow_run (
    workflow_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    workflow_type text NOT NULL CHECK (workflow_type IN (
        'ingestion', 'source_sync', 'suggestion', 'evaluation', 'release',
        'incident', 'rollback', 'reconciliation', 'integrity_check'
    )),
    subject_type text NOT NULL CHECK (subject_type IN (
        'job_run', 'release', 'incident', 'rollback_record', 'evaluation_run',
        'knowledge_base', 'source', 'reconciliation_record'
    )),
    subject_id text NOT NULL,
    state text NOT NULL DEFAULT 'queued' CHECK (state IN (
        'queued', 'running', 'paused', 'waiting_for_approval', 'completed', 'failed', 'cancelled'
    )),
    current_step text,
    last_checkpoint_at timestamptz,
    started_at timestamptz,
    ended_at timestamptz,
    error_code text,
    resume_count integer NOT NULL DEFAULT 0,
    last_resumed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE workflow_conflict_rule (
    rule_id text PRIMARY KEY,
    workflow_type_a text NOT NULL,
    workflow_type_b text NOT NULL,
    subject_type text NOT NULL,
    rationale text,
    enforced boolean NOT NULL DEFAULT true,
    approved_by text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE job_run (
    job_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    job_type text NOT NULL CHECK (job_type IN (
        'upload_ingestion', 'preload_sync', 'reindex', 'suggestion_generation',
        'evaluation', 'reconciliation', 'integrity_check'
    )),
    kb_id text REFERENCES knowledge_base(kb_id),
    source_id text REFERENCES source(source_id),
    snapshot_id text,
    workflow_id text NOT NULL UNIQUE REFERENCES workflow_run(workflow_id),
    idempotency_id text,
    triggered_by text,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE TABLE snapshot (
    snapshot_id text PRIMARY KEY,
    source_id text NOT NULL REFERENCES source(source_id),
    source_version_id text NOT NULL REFERENCES source_version(source_version_id),
    job_id text REFERENCES job_run(job_id),
    status text NOT NULL CHECK (status IN ('complete', 'partial', 'failed')),
    page_count integer NOT NULL DEFAULT 0 CHECK (page_count >= 0),
    manifest_digest text NOT NULL,
    source_version_label_snapshot text NOT NULL,
    licence_spdx_snapshot text,
    licence_reference_snapshot text,
    verification_state_snapshot text NOT NULL,
    started_at timestamptz NOT NULL,
    completed_at timestamptz,
    previous_snapshot_id text REFERENCES snapshot(snapshot_id)
);

ALTER TABLE source_page
    ADD CONSTRAINT source_page_first_snapshot_fk
    FOREIGN KEY (first_seen_snapshot_id) REFERENCES snapshot(snapshot_id);

CREATE TABLE snapshot_page (
    snapshot_page_id text PRIMARY KEY,
    snapshot_id text NOT NULL REFERENCES snapshot(snapshot_id),
    page_id text NOT NULL REFERENCES source_page(page_id),
    canonical_url text NOT NULL,
    title text,
    http_status integer,
    content_digest text,
    fetch_status text NOT NULL,
    extraction_status text,
    error_code text,
    raw_object_key text REFERENCES stored_object(object_key),
    UNIQUE (snapshot_id, page_id)
);

CREATE TABLE snapshot_diff (
    diff_id text PRIMARY KEY,
    source_id text NOT NULL REFERENCES source(source_id),
    from_snapshot_id text NOT NULL REFERENCES snapshot(snapshot_id),
    to_snapshot_id text NOT NULL REFERENCES snapshot(snapshot_id),
    pages_added integer NOT NULL DEFAULT 0,
    pages_changed integer NOT NULL DEFAULT 0,
    pages_removed integer NOT NULL DEFAULT 0,
    detail_object_key text REFERENCES stored_object(object_key),
    triggered_by text,
    created_at timestamptz NOT NULL DEFAULT now(),
    approval_id text,
    UNIQUE (from_snapshot_id, to_snapshot_id)
);

CREATE TABLE job_item (
    item_id text PRIMARY KEY,
    job_id text NOT NULL REFERENCES job_run(job_id),
    item_type text NOT NULL,
    doc_id text,
    doc_version_id text,
    snapshot_page_id text REFERENCES snapshot_page(snapshot_page_id),
    current_stage text,
    state text NOT NULL DEFAULT 'received' CHECK (state IN (
        'received', 'processing', 'indexed', 'quarantined', 'failed', 'duplicate'
    )),
    attempt_count integer NOT NULL DEFAULT 0,
    error_code text,
    error_detail text,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    CHECK (state NOT IN ('quarantined', 'failed', 'duplicate') OR error_code IS NOT NULL)
);

CREATE TABLE workflow_step (
    step_id text PRIMARY KEY,
    workflow_id text NOT NULL REFERENCES workflow_run(workflow_id),
    step_name text NOT NULL,
    step_seq integer NOT NULL,
    status text NOT NULL,
    attempt integer NOT NULL DEFAULT 1,
    started_at timestamptz,
    ended_at timestamptz,
    checkpoint_ref text,
    error_code text,
    UNIQUE (workflow_id, step_name, attempt)
);

CREATE TABLE job_stage (
    stage_id text PRIMARY KEY,
    item_id text NOT NULL REFERENCES job_item(item_id),
    job_id text NOT NULL REFERENCES job_run(job_id),
    stage text NOT NULL CHECK (stage IN (
        'validation', 'extraction', 'chunking', 'embedding',
        'index_construction', 'index_validation_activation'
    )),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending', 'running', 'succeeded', 'failed', 'skipped', 'reused'
    )),
    attempt integer NOT NULL DEFAULT 1,
    idempotency_key text NOT NULL UNIQUE,
    inputs_ref jsonb NOT NULL DEFAULT '{}'::jsonb,
    output_ref jsonb NOT NULL DEFAULT '{}'::jsonb,
    checkpoint_ref text,
    error_code text,
    error_detail text,
    started_at timestamptz,
    completed_at timestamptz,
    supersedes_stage_id text REFERENCES job_stage(stage_id),
    UNIQUE (item_id, stage, attempt)
);

CREATE UNIQUE INDEX job_stage_succeeded_uq ON job_stage (item_id, stage) WHERE status = 'succeeded';

CREATE TABLE idempotency_record (
    idempotency_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    scope text NOT NULL CHECK (scope IN ('api_request', 'job', 'stage')),
    idempotency_key text NOT NULL,
    request_hash text NOT NULL,
    job_id text REFERENCES job_run(job_id),
    workflow_id text REFERENCES workflow_run(workflow_id),
    item_id text REFERENCES job_item(item_id),
    state text NOT NULL CHECK (state IN ('in_progress', 'completed', 'failed')),
    result_ref text,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    UNIQUE (tenant_id, scope, idempotency_key)
);

ALTER TABLE job_run
    ADD CONSTRAINT job_run_idempotency_fk
    FOREIGN KEY (idempotency_id) REFERENCES idempotency_record(idempotency_id);

CREATE TABLE dead_letter_record (
    dlq_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    source_type text NOT NULL CHECK (source_type IN ('job_item', 'telemetry', 'suggestion')),
    source_ref text NOT NULL,
    error_code text NOT NULL,
    error_detail text,
    attempts integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    resolved_by text
);

CREATE TABLE document (
    doc_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    data_classification text NOT NULL CHECK (data_classification IN ('production', 'evaluation', 'test')),
    source_id text REFERENCES source(source_id),
    source_page_id text REFERENCES source_page(page_id),
    title text,
    doc_type text,
    owner_actor_id text REFERENCES actor(actor_id),
    lifecycle_state text NOT NULL DEFAULT 'received',
    current_version_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by text,
    deleted_at timestamptz,
    deleted_by text
);

CREATE UNIQUE INDEX document_tenant_source_page_uq
    ON document (tenant_id, source_id, source_page_id)
    WHERE source_page_id IS NOT NULL;

CREATE TABLE document_kb (
    doc_id text NOT NULL REFERENCES document(doc_id),
    kb_id text NOT NULL REFERENCES knowledge_base(kb_id),
    linked_at timestamptz NOT NULL DEFAULT now(),
    linked_by text,
    PRIMARY KEY (doc_id, kb_id)
);

CREATE TABLE document_version (
    doc_version_id text PRIMARY KEY,
    doc_id text NOT NULL REFERENCES document(doc_id),
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    version_no integer NOT NULL CHECK (version_no >= 1),
    original_filename text NOT NULL,
    upload_channel text NOT NULL CHECK (upload_channel IN ('ui', 'api', 'preloaded')),
    uploaded_by_actor_id text NOT NULL REFERENCES actor(actor_id),
    uploaded_at timestamptz NOT NULL DEFAULT now(),
    content_digest text NOT NULL,
    mime_type text,
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    page_count integer,
    char_count integer,
    original_file_object_key text NOT NULL REFERENCES stored_object(object_key),
    extracted_text_object_key text REFERENCES stored_object(object_key),
    extraction_status text,
    parser_name text,
    parser_version text,
    extraction_warnings jsonb NOT NULL DEFAULT '[]'::jsonb,
    job_id text REFERENCES job_run(job_id),
    chunking_config_version_id text REFERENCES config_version(config_version_id),
    embedding_config_version_id text REFERENCES config_version(config_version_id),
    supersedes_version_id text REFERENCES document_version(doc_version_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by text,
    UNIQUE (doc_id, version_no)
);

ALTER TABLE document
    ADD CONSTRAINT document_current_version_fk
    FOREIGN KEY (current_version_id) REFERENCES document_version(doc_version_id);

ALTER TABLE source
    ADD CONSTRAINT source_tenant_scope_chk CHECK ((scope = 'tenant' AND tenant_id IS NOT NULL) OR (scope = 'platform' AND tenant_id IS NULL));

CREATE TABLE chunk (
    chunk_id text PRIMARY KEY,
    doc_version_id text NOT NULL REFERENCES document_version(doc_version_id),
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    chunk_index integer NOT NULL CHECK (chunk_index >= 0),
    content_hash text NOT NULL,
    char_start integer NOT NULL CHECK (char_start >= 0),
    char_end integer NOT NULL CHECK (char_end > char_start),
    text_object_key text NOT NULL REFERENCES stored_object(object_key),
    heading_path text,
    page_ref text,
    token_count integer,
    UNIQUE (doc_version_id, chunk_index)
);

CREATE TABLE embedding (
    embedding_id text PRIMARY KEY,
    chunk_id text NOT NULL REFERENCES chunk(chunk_id),
    embedding_model_version_id text NOT NULL REFERENCES artifact(artifact_id),
    embedding_config_version_id text NOT NULL REFERENCES config_version(config_version_id),
    dimensions integer,
    vector_key text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (chunk_id, embedding_model_version_id, embedding_config_version_id)
);

CREATE TABLE index_version (
    index_version_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    kb_id text NOT NULL REFERENCES knowledge_base(kb_id),
    data_classification text NOT NULL CHECK (data_classification IN ('production', 'evaluation', 'test')),
    doc_id text REFERENCES document(doc_id),
    version_no integer NOT NULL,
    chunking_config_version_id text REFERENCES config_version(config_version_id),
    embedding_config_version_id text REFERENCES config_version(config_version_id),
    snapshot_id text REFERENCES snapshot(snapshot_id),
    state text NOT NULL DEFAULT 'building' CHECK (state IN (
        'building', 'validating', 'validated', 'active', 'superseded', 'failed'
    )),
    manifest_digest text,
    validation_result text NOT NULL DEFAULT 'pending' CHECK (validation_result IN ('pending', 'pass', 'fail')),
    validated_at timestamptz,
    validation_report_object_key text REFERENCES stored_object(object_key),
    created_at timestamptz NOT NULL DEFAULT now(),
    activated_at timestamptz,
    superseded_at timestamptz,
    previous_index_version_id text REFERENCES index_version(index_version_id),
    CHECK (state NOT IN ('active', 'validated') OR validation_result = 'pass')
);

CREATE UNIQUE INDEX index_version_kb_doc_version_uq
    ON index_version (kb_id, COALESCE(doc_id, ''), version_no);
CREATE UNIQUE INDEX index_version_active_uq ON index_version (kb_id, COALESCE(doc_id, '')) WHERE state = 'active';

CREATE TABLE index_version_chunk (
    index_version_id text NOT NULL REFERENCES index_version(index_version_id),
    chunk_id text NOT NULL REFERENCES chunk(chunk_id),
    embedding_id text NOT NULL REFERENCES embedding(embedding_id),
    status text NOT NULL CHECK (status IN ('indexed', 'excluded')),
    PRIMARY KEY (index_version_id, chunk_id, embedding_id)
);

CREATE TABLE release_candidate (
    release_candidate_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by text
);

CREATE TABLE gate_result (
    gate_id text PRIMARY KEY,
    candidate_id text REFERENCES release_candidate(release_candidate_id),
    evaluation_run_id text,
    environment text NOT NULL CHECK (environment IN ('development', 'staging', 'production')),
    gate_type text NOT NULL CHECK (gate_type IN ('tests', 'quality', 'load', 'failure', 'security')),
    result text NOT NULL CHECK (result IN ('pass', 'fail')),
    report_object_key text REFERENCES stored_object(object_key),
    run_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE evidence_bundle (
    bundle_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    incident_id text,
    approval_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by text,
    manifest_digest text,
    redaction_policy_version text,
    completeness_state text NOT NULL DEFAULT 'pending'
        CHECK (completeness_state IN ('pending', 'incomplete', 'validated')),
    validated_at timestamptz,
    validated_by text,
    completeness_report_object_key text REFERENCES stored_object(object_key)
);

CREATE TABLE approval_request (
    approval_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    action_type text NOT NULL CHECK (action_type IN (
        'production_release', 'rollback', 'config_change', 'source_registry_change',
        'alert_suppression', 'raw_content_access', 'deletion_purge', 'corpus_change',
        'quarantine_release', 'verification_waiver'
    )),
    target_type text NOT NULL CHECK (target_type IN (
        'release', 'rollback_record', 'config_change', 'source', 'alert_suppression',
        'raw_content_grant', 'document', 'source_registry_change', 'quarantine_record',
        'verification_waiver'
    )),
    target_id text NOT NULL,
    environment text CHECK (environment IS NULL OR environment IN ('development', 'staging', 'production')),
    release_candidate_id text REFERENCES release_candidate(release_candidate_id),
    proposed_action jsonb NOT NULL DEFAULT '{}'::jsonb,
    risk_summary text,
    evidence_bundle_id text,
    required_approvals integer NOT NULL CHECK (required_approvals >= 1),
    required_roles jsonb NOT NULL DEFAULT '[]'::jsonb,
    approval_policy_version text NOT NULL,
    binding_digest text NOT NULL,
    requested_by text NOT NULL REFERENCES actor(actor_id),
    requested_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN (
        'pending', 'approved', 'rejected', 'expired', 'withdrawn', 'invalidated'
    )),
    state_reason text,
    correlation_id text,
    CHECK (expires_at > requested_at)
);

CREATE TABLE approval_gate (
    approval_id text NOT NULL REFERENCES approval_request(approval_id),
    gate_id text NOT NULL REFERENCES gate_result(gate_id),
    bound_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (approval_id, gate_id)
);

CREATE TABLE approval_decision (
    decision_id text PRIMARY KEY,
    approval_id text NOT NULL REFERENCES approval_request(approval_id),
    approver_id text NOT NULL REFERENCES actor(actor_id),
    approver_role text,
    decision text NOT NULL CHECK (decision IN ('approve', 'reject')),
    rationale text NOT NULL,
    decided_at timestamptz NOT NULL DEFAULT now(),
    reauthenticated_at timestamptz NOT NULL,
    correlation_id text,
    UNIQUE (approval_id, approver_id)
);

CREATE TABLE config_change (
    change_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    scope_type text NOT NULL CHECK (scope_type IN ('tenant', 'knowledge_base', 'source')),
    scope_id text NOT NULL,
    config_key text NOT NULL,
    config_version_id text REFERENCES config_version(config_version_id),
    old_digest text NOT NULL,
    new_digest text NOT NULL,
    changed_by text NOT NULL REFERENCES actor(actor_id),
    approval_id text NOT NULL REFERENCES approval_request(approval_id),
    environment text CHECK (environment IS NULL OR environment IN ('development', 'staging', 'production')),
    effective_at timestamptz,
    state text NOT NULL DEFAULT 'pending_approval' CHECK (state IN (
        'pending_approval', 'approved', 'applied', 'failed', 'rejected', 'expired', 'withdrawn', 'invalidated'
    )),
    applied_at timestamptz,
    applied_by text,
    application_error text,
    correlation_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (old_digest <> new_digest)
);

CREATE TABLE source_registry_change (
    change_id text PRIMARY KEY,
    source_id text REFERENCES source(source_id),
    change_type text NOT NULL CHECK (change_type IN (
        'add_source', 'enable', 'disable', 'version_boundary_update', 'licence_update', 'corpus_boundary'
    )),
    before_digest text,
    after_digest text,
    requested_by text NOT NULL REFERENCES actor(actor_id),
    approval_id text NOT NULL REFERENCES approval_request(approval_id),
    state text NOT NULL DEFAULT 'pending_approval' CHECK (state IN (
        'pending_approval', 'approved', 'applied', 'rejected', 'expired', 'withdrawn', 'invalidated'
    )),
    effective_at timestamptz,
    applied_at timestamptz,
    changed_at timestamptz NOT NULL DEFAULT now(),
    note text
);

CREATE TABLE raw_content_grant (
    grant_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    actor_id text NOT NULL REFERENCES actor(actor_id),
    scope_type text NOT NULL CHECK (scope_type IN ('tenant', 'knowledge_base', 'source')),
    scope_id text NOT NULL,
    purpose text NOT NULL,
    approval_id text NOT NULL REFERENCES approval_request(approval_id),
    state text NOT NULL DEFAULT 'requested' CHECK (state IN ('requested', 'active', 'expired', 'revoked', 'rejected')),
    starts_at timestamptz,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE release (
    release_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    candidate_id text NOT NULL REFERENCES release_candidate(release_candidate_id),
    environment text NOT NULL CHECK (environment IN ('development', 'staging', 'production')),
    stage text,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending', 'approved', 'deployed', 'verified', 'rolled_back', 'failed'
    )),
    approval_id text REFERENCES approval_request(approval_id),
    deployed_at timestamptz,
    deployed_by text,
    evidence_bundle_id text REFERENCES evidence_bundle(bundle_id),
    verification_waiver_id text,
    is_known_good boolean NOT NULL DEFAULT false,
    known_good_marked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE verification_waiver (
    waiver_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    release_id text NOT NULL REFERENCES release(release_id),
    approval_id text NOT NULL REFERENCES approval_request(approval_id),
    failed_check_ref text NOT NULL,
    check_type text NOT NULL CHECK (check_type IN ('tests', 'quality', 'load', 'failure', 'security')),
    rationale text NOT NULL,
    granted_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'requested' CHECK (state IN ('requested', 'active', 'expired', 'revoked', 'used')),
    applied_by text,
    used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (expires_at > granted_at)
);

CREATE UNIQUE INDEX verification_waiver_active_uq ON verification_waiver (release_id, check_type) WHERE state = 'active';

CREATE TABLE quarantine_record (
    quarantine_id text PRIMARY KEY,
    doc_id text REFERENCES document(doc_id),
    doc_version_id text REFERENCES document_version(doc_version_id),
    snapshot_page_id text REFERENCES snapshot_page(snapshot_page_id),
    item_id text REFERENCES job_item(item_id),
    reason_code text NOT NULL,
    detail text,
    state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'released', 'rejected')),
    resolved_by text,
    approval_id text REFERENCES approval_request(approval_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz
);

CREATE TABLE evidence_item (
    item_id text PRIMARY KEY,
    bundle_id text NOT NULL REFERENCES evidence_bundle(bundle_id),
    item_type text NOT NULL CHECK (item_type IN (
        'metric_snapshot', 'log_excerpt', 'trace', 'affected_request', 'version_record',
        'config_change', 'approval_record', 'audit_event', 'timeline_event',
        'deployment_record', 'evaluation_report', 'stored_object', 'external_document'
    )),
    ref_type text NOT NULL,
    ref_id text NOT NULL,
    stored_object_key text REFERENCES stored_object(object_key),
    digest text,
    validated boolean NOT NULL DEFAULT false,
    validated_at timestamptz,
    notes text,
    UNIQUE (bundle_id, item_type, ref_id)
);

ALTER TABLE approval_request
    ADD CONSTRAINT approval_request_evidence_bundle_fk
    FOREIGN KEY (evidence_bundle_id) REFERENCES evidence_bundle(bundle_id);
ALTER TABLE evidence_bundle
    ADD CONSTRAINT evidence_bundle_approval_fk
    FOREIGN KEY (approval_id) REFERENCES approval_request(approval_id);
ALTER TABLE stored_object
    ADD CONSTRAINT stored_object_purge_approval_fk
    FOREIGN KEY (purge_approval_id) REFERENCES approval_request(approval_id);
ALTER TABLE release
    ADD CONSTRAINT release_verification_waiver_fk
    FOREIGN KEY (verification_waiver_id) REFERENCES verification_waiver(waiver_id);

CREATE TABLE audit_event (
    event_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    chain_seq bigint NOT NULL CHECK (chain_seq >= 1),
    occurred_at timestamptz NOT NULL,
    actor_id text REFERENCES actor(actor_id),
    action text NOT NULL,
    object_type text NOT NULL,
    object_id text NOT NULL,
    before_ref text,
    after_ref text,
    version_ids jsonb NOT NULL DEFAULT '{}'::jsonb,
    correlation_id text,
    approval_id text REFERENCES approval_request(approval_id),
    outcome text NOT NULL,
    hash_alg text NOT NULL DEFAULT 'sha256' CHECK (hash_alg = 'sha256'),
    hash_format_version integer NOT NULL DEFAULT 1 CHECK (hash_format_version = 1),
    previous_event_hash text NOT NULL,
    event_hash text NOT NULL,
    UNIQUE (tenant_id, chain_seq)
);

CREATE TABLE audit_head_anchor (
    anchor_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    chain_seq bigint NOT NULL,
    head_hash text NOT NULL,
    anchored_at timestamptz NOT NULL DEFAULT now(),
    anchor_method text NOT NULL CHECK (anchor_method IN ('signed_checkpoint', 'external_store')),
    anchor_ref text,
    signature text
);

CREATE TABLE audit_verification_run (
    verification_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    from_seq bigint,
    to_seq bigint,
    checked_count integer NOT NULL DEFAULT 0,
    result text NOT NULL CHECK (result IN ('pass', 'mismatch')),
    first_mismatch_seq bigint,
    report_object_key text REFERENCES stored_object(object_key),
    alert_id text,
    started_at timestamptz NOT NULL,
    completed_at timestamptz
);

CREATE TABLE audit_outbox (
    outbox_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    event_id text NOT NULL UNIQUE,
    payload jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'failed')),
    attempts integer NOT NULL DEFAULT 0,
    next_attempt_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    last_error text
);

-- Append-only and state-guard triggers.
CREATE FUNCTION prevent_audit_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_event is append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER audit_event_no_update_delete
BEFORE UPDATE OR DELETE ON audit_event
FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();

CREATE FUNCTION prevent_approval_decision_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'approval_decision is insert-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER approval_decision_no_update_delete
BEFORE UPDATE OR DELETE ON approval_decision
FOR EACH ROW EXECUTE FUNCTION prevent_approval_decision_mutation();

CREATE FUNCTION enforce_quarantine_release() RETURNS trigger AS $$
DECLARE req approval_request%ROWTYPE;
BEGIN
    IF NEW.state = 'released' THEN
        IF NEW.approval_id IS NULL THEN
            RAISE EXCEPTION 'quarantine release requires approval_id';
        END IF;
        SELECT * INTO req FROM approval_request WHERE approval_id = NEW.approval_id;
        IF NOT FOUND OR req.state <> 'approved'
           OR req.action_type <> 'quarantine_release'
           OR req.target_type <> 'quarantine_record'
           OR req.target_id <> NEW.quarantine_id THEN
            RAISE EXCEPTION 'quarantine release requires an approved quarantine_release request for this record';
        END IF;
        IF req.evidence_bundle_id IS NULL THEN
            RAISE EXCEPTION 'quarantine release requires recorded validation evidence';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER quarantine_release_guard
BEFORE INSERT OR UPDATE ON quarantine_record
FOR EACH ROW EXECUTE FUNCTION enforce_quarantine_release();

CREATE FUNCTION enforce_verification_waiver_active() RETURNS trigger AS $$
DECLARE req approval_request%ROWTYPE;
BEGIN
    IF NEW.state = 'active' THEN
        IF NEW.expires_at <= now() THEN
            RAISE EXCEPTION 'active verification waiver must be unexpired';
        END IF;
        SELECT * INTO req FROM approval_request WHERE approval_id = NEW.approval_id;
        IF NOT FOUND OR req.state <> 'approved'
           OR req.action_type <> 'verification_waiver'
           OR req.target_type <> 'verification_waiver'
           OR req.target_id <> NEW.waiver_id THEN
            RAISE EXCEPTION 'active verification waiver requires an approved verification_waiver request for this waiver';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER verification_waiver_active_guard
BEFORE INSERT OR UPDATE ON verification_waiver
FOR EACH ROW EXECUTE FUNCTION enforce_verification_waiver_active();

CREATE FUNCTION enforce_approved_change_application() RETURNS trigger AS $$
DECLARE req approval_request%ROWTYPE;
BEGIN
    IF NEW.state = 'applied' THEN
        SELECT * INTO req FROM approval_request WHERE approval_id = NEW.approval_id;
        IF NOT FOUND OR req.state <> 'approved' OR req.target_id <> NEW.change_id THEN
            RAISE EXCEPTION 'applied change requires an approved request bound to this change';
        END IF;
        IF TG_TABLE_NAME = 'config_change' AND req.action_type <> 'config_change' THEN
            RAISE EXCEPTION 'config_change application requires action_type=config_change';
        END IF;
        IF TG_TABLE_NAME = 'source_registry_change' AND req.action_type <> 'source_registry_change' THEN
            RAISE EXCEPTION 'source_registry_change application requires action_type=source_registry_change';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER config_change_application_guard
BEFORE INSERT OR UPDATE ON config_change
FOR EACH ROW EXECUTE FUNCTION enforce_approved_change_application();

CREATE TRIGGER source_registry_change_application_guard
BEFORE INSERT OR UPDATE ON source_registry_change
FOR EACH ROW EXECUTE FUNCTION enforce_approved_change_application();

-- RLS foundation and least-privilege application role.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_app') THEN
        CREATE ROLE rag_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;
END;
$$;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'knowledge_base', 'document', 'document_version', 'chunk', 'index_version',
        'config_version', 'workflow_run', 'job_run', 'idempotency_record',
        'release_candidate', 'approval_request', 'evidence_bundle', 'verification_waiver',
        'config_change', 'raw_content_grant', 'audit_event', 'audit_head_anchor', 'audit_outbox', 'audit_verification_run'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I USING (tenant_id = current_setting(''app.tenant_id'', true)) WITH CHECK (tenant_id = current_setting(''app.tenant_id'', true))',
            t
        );
    END LOOP;
END;
$$;

GRANT USAGE ON SCHEMA public TO rag_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO rag_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO rag_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO rag_app;
