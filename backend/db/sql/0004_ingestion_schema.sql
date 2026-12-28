-- ITER-003 Step 4: document metadata/lifecycle and reconciliation records,
-- plus narrow quarantine-release write grant for the approval writer role.

CREATE TABLE document_metadata (
    doc_version_id text NOT NULL REFERENCES document_version(doc_version_id),
    meta_key text NOT NULL,
    meta_value text,
    value_type text NOT NULL DEFAULT 'text'
        CHECK (value_type IN ('text', 'number', 'boolean', 'date', 'json')),
    PRIMARY KEY (doc_version_id, meta_key)
);

CREATE TABLE document_lifecycle_event (
    event_id text PRIMARY KEY,
    doc_id text NOT NULL REFERENCES document(doc_id),
    from_state text,
    to_state text NOT NULL,
    actor_id text REFERENCES actor(actor_id),
    reason_code text,
    approval_id text REFERENCES approval_request(approval_id),
    occurred_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE reconciliation_record (
    recon_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    trigger text NOT NULL CHECK (trigger IN ('recovery', 'manual', 'scheduled')),
    kb_id text REFERENCES knowledge_base(kb_id),
    job_id text REFERENCES job_run(job_id),
    workflow_id text REFERENCES workflow_run(workflow_id),
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    records_checked integer NOT NULL DEFAULT 0 CHECK (records_checked >= 0),
    duplicates_found integer NOT NULL DEFAULT 0 CHECK (duplicates_found >= 0),
    missing_found integer NOT NULL DEFAULT 0 CHECK (missing_found >= 0),
    inconsistencies_found integer NOT NULL DEFAULT 0 CHECK (inconsistencies_found >= 0),
    report_object_key text REFERENCES stored_object(object_key),
    report_digest text,
    status text NOT NULL DEFAULT 'pass' CHECK (status IN ('pass', 'fail', 'error'))
);

CREATE OR REPLACE FUNCTION prevent_lifecycle_event_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'document lifecycle events are append-only';
END;
$$;

CREATE TRIGGER document_lifecycle_event_no_update_delete
    BEFORE UPDATE OR DELETE ON document_lifecycle_event
    FOR EACH ROW EXECUTE FUNCTION prevent_lifecycle_event_mutation();

ALTER TABLE document_metadata ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON document_metadata;
CREATE POLICY tenant_isolation ON document_metadata
    USING (
        public.app_current_tenant() IS NOT NULL AND EXISTS (
            SELECT 1 FROM document_version dv
            JOIN document d ON d.doc_id = dv.doc_id
            WHERE dv.doc_version_id = document_metadata.doc_version_id
              AND d.tenant_id = public.app_current_tenant()
        )
    )
    WITH CHECK (
        public.app_current_tenant() IS NOT NULL AND EXISTS (
            SELECT 1 FROM document_version dv
            JOIN document d ON d.doc_id = dv.doc_id
            WHERE dv.doc_version_id = document_metadata.doc_version_id
              AND d.tenant_id = public.app_current_tenant()
        )
    );

ALTER TABLE document_lifecycle_event ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON document_lifecycle_event;
CREATE POLICY tenant_isolation ON document_lifecycle_event
    USING (
        public.app_current_tenant() IS NOT NULL AND EXISTS (
            SELECT 1 FROM document d
            WHERE d.doc_id = document_lifecycle_event.doc_id
              AND d.tenant_id = public.app_current_tenant()
        )
    )
    WITH CHECK (
        public.app_current_tenant() IS NOT NULL AND EXISTS (
            SELECT 1 FROM document d
            WHERE d.doc_id = document_lifecycle_event.doc_id
              AND d.tenant_id = public.app_current_tenant()
        )
    );

ALTER TABLE reconciliation_record ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON reconciliation_record;
CREATE POLICY tenant_isolation ON reconciliation_record
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

GRANT SELECT, INSERT, UPDATE ON TABLE
    document_metadata, document_lifecycle_event, reconciliation_record
TO rag_app;
