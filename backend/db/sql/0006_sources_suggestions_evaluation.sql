-- ITER-003 Step 6: fixture sources, suggestions and isolated evaluation harness.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_eval') THEN
        EXECUTE 'CREATE ROLE rag_eval NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE';
    END IF;
END
$$;

CREATE TABLE tenant_source_enablement (
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    source_id text NOT NULL REFERENCES source(source_id),
    kb_id text NOT NULL REFERENCES knowledge_base(kb_id),
    enabled boolean NOT NULL DEFAULT false,
    enabled_by text REFERENCES actor(actor_id),
    approval_id text REFERENCES approval_request(approval_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    disabled_at timestamptz,
    PRIMARY KEY (tenant_id, source_id, kb_id)
);

CREATE TABLE source_access_grant (
    grant_id text PRIMARY KEY,
    source_id text NOT NULL REFERENCES source(source_id),
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    subject_type text NOT NULL CHECK (subject_type IN ('role', 'actor', 'tenant')),
    subject_id text NOT NULL,
    permission text NOT NULL CHECK (permission IN ('view', 'use')),
    granted_by text,
    granted_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    UNIQUE (source_id, tenant_id, subject_type, subject_id, permission)
);

CREATE TABLE document_provenance (
    doc_version_id text PRIMARY KEY REFERENCES document_version(doc_version_id),
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    source_id text NOT NULL REFERENCES source(source_id),
    source_version_id text NOT NULL REFERENCES source_version(source_version_id),
    snapshot_id text NOT NULL REFERENCES snapshot(snapshot_id),
    snapshot_page_id text NOT NULL REFERENCES snapshot_page(snapshot_page_id),
    source_page_id text NOT NULL REFERENCES source_page(page_id),
    canonical_url text NOT NULL,
    anchor text,
    page_checksum text NOT NULL,
    fetched_at timestamptz NOT NULL,
    licence_spdx text NOT NULL,
    licence_reference text NOT NULL,
    source_version_label text NOT NULL
);

CREATE TABLE source_status_event (
    event_id text PRIMARY KEY,
    source_id text NOT NULL REFERENCES source(source_id),
    tenant_id text REFERENCES tenant(tenant_id),
    status text NOT NULL CHECK (status IN (
        'pending_verification', 'verified', 'indexed', 'stale', 'failed', 'disabled'
    )),
    error_code text,
    detail text,
    job_id text REFERENCES job_run(job_id),
    observed_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE suggestion (
    suggestion_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    kb_id text NOT NULL REFERENCES knowledge_base(kb_id),
    scope text NOT NULL CHECK (scope IN ('document', 'kb')),
    doc_version_id text REFERENCES document_version(doc_version_id),
    question_text text NOT NULL,
    confidence double precision NOT NULL DEFAULT 0.0,
    state text NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'stale', 'removed')),
    job_id text REFERENCES job_run(job_id),
    model_version_id text REFERENCES artifact(artifact_id),
    prompt_version_id text REFERENCES artifact(artifact_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    superseded_by text REFERENCES suggestion(suggestion_id),
    invalidated_at timestamptz,
    invalidated_reason text CHECK (invalidated_reason IN (
        'doc_version_superseded', 'chunking_config_changed',
        'embedding_config_changed', 'retrieval_config_changed'
    )),
    CHECK (scope = 'kb' OR doc_version_id IS NOT NULL)
);
CREATE UNIQUE INDEX suggestion_active_question_uq
    ON suggestion (tenant_id, kb_id, coalesce(doc_version_id, ''), lower(question_text))
    WHERE state = 'active';

CREATE TABLE suggestion_validation (
    validation_id text PRIMARY KEY,
    suggestion_id text NOT NULL REFERENCES suggestion(suggestion_id),
    job_id text REFERENCES job_run(job_id),
    config_version_id text NOT NULL REFERENCES config_version(config_version_id),
    thresholds_snapshot jsonb NOT NULL,
    top_score double precision NOT NULL,
    coverage_score double precision NOT NULL,
    decision text NOT NULL,
    reason_code text,
    validated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (suggestion_id, validated_at)
);

CREATE TABLE suggestion_evidence (
    suggestion_id text NOT NULL REFERENCES suggestion(suggestion_id),
    chunk_id text NOT NULL REFERENCES chunk(chunk_id),
    doc_version_id text REFERENCES document_version(doc_version_id),
    support_score double precision NOT NULL DEFAULT 0.0,
    validation_id text REFERENCES suggestion_validation(validation_id),
    validated boolean NOT NULL DEFAULT false,
    PRIMARY KEY (suggestion_id, chunk_id)
);

ALTER TABLE tenant_source_enablement ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON tenant_source_enablement
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

ALTER TABLE source_access_grant ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON source_access_grant
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

ALTER TABLE document_provenance ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON document_provenance
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

ALTER TABLE source_status_event ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON source_status_event
    USING (
        tenant_id = public.app_current_tenant()
        OR EXISTS (
            SELECT 1 FROM source s WHERE s.source_id = source_status_event.source_id
              AND s.scope = 'platform'
        )
    )
    WITH CHECK (
        tenant_id = public.app_current_tenant()
        OR EXISTS (
            SELECT 1 FROM source s WHERE s.source_id = source_status_event.source_id
              AND s.scope = 'platform'
        )
    );

ALTER TABLE suggestion ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON suggestion
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

ALTER TABLE suggestion_validation ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON suggestion_validation
    USING (EXISTS (
        SELECT 1 FROM suggestion s WHERE s.suggestion_id = suggestion_validation.suggestion_id
          AND s.tenant_id = public.app_current_tenant()
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM suggestion s WHERE s.suggestion_id = suggestion_validation.suggestion_id
          AND s.tenant_id = public.app_current_tenant()
    ));

ALTER TABLE suggestion_evidence ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON suggestion_evidence
    USING (EXISTS (
        SELECT 1 FROM suggestion s WHERE s.suggestion_id = suggestion_evidence.suggestion_id
          AND s.tenant_id = public.app_current_tenant()
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM suggestion s WHERE s.suggestion_id = suggestion_evidence.suggestion_id
          AND s.tenant_id = public.app_current_tenant()
    ));

GRANT SELECT, INSERT, UPDATE ON TABLE
    tenant_source_enablement, source_access_grant, document_provenance,
    source_status_event, suggestion, suggestion_validation, suggestion_evidence
TO rag_app;

-- Separate rag_eval database is provisioned by migration 0006; production
-- roles have no CONNECT privilege there. rag_eval keeps only narrow production
-- access needed to record evaluation gate results/audit and shared report
-- metadata; it cannot serve production retrieval.
GRANT USAGE ON SCHEMA public TO rag_eval;
GRANT EXECUTE ON FUNCTION public.app_current_tenant() TO rag_eval;
GRANT SELECT, INSERT ON TABLE public.stored_object TO rag_eval;
GRANT SELECT, INSERT ON TABLE public.gate_result TO rag_eval;
GRANT SELECT ON TABLE public.index_version, public.artifact, public.config_version TO rag_eval;
GRANT SELECT, REFERENCES ON TABLE public.release_candidate TO rag_eval;
GRANT SELECT ON TABLE public.approval_request, public.approval_gate TO rag_eval;
GRANT SELECT, INSERT ON TABLE public.audit_event TO rag_eval;

ALTER TABLE public.gate_result ADD COLUMN IF NOT EXISTS tenant_id text;
CREATE INDEX IF NOT EXISTS gate_result_eval_tenant_idx
    ON public.gate_result (tenant_id, evaluation_run_id)
    WHERE evaluation_run_id IS NOT NULL;

ALTER TABLE public.gate_result ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS eval_gate_tenant_isolation ON public.gate_result;
CREATE POLICY eval_gate_tenant_isolation ON public.gate_result
    FOR ALL TO rag_eval
    USING (evaluation_run_id IS NOT NULL AND tenant_id = public.app_current_tenant())
    WITH CHECK (candidate_id IS NULL AND evaluation_run_id IS NOT NULL
        AND tenant_id = public.app_current_tenant());
DROP POLICY IF EXISTS gate_tenant_attribution ON public.gate_result;
CREATE POLICY gate_tenant_attribution ON public.gate_result
    FOR SELECT
    USING (tenant_id IS NOT NULL AND tenant_id = public.app_current_tenant());

-- Allow an enabled source to carry the stale status without clearing its licence.
ALTER TABLE public.source DROP CONSTRAINT IF EXISTS source_check1;
ALTER TABLE public.source ADD CONSTRAINT source_enabled_licence_check
    CHECK (NOT enabled OR (licence_spdx IS NOT NULL AND licence_spdx <> ''
           AND status IN ('verified', 'indexed', 'stale', 'failed')));
