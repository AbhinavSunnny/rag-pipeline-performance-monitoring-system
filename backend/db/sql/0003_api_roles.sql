-- ITER-003 Step 3: least-privilege approval/evidence writer role.
-- Adds a dedicated NOLOGIN role; existing rag_app remains read/business-write
-- only and loses EXECUTE on the evidence validation function.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_approval_writer') THEN
        CREATE ROLE rag_approval_writer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;
END;
$$;

REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM rag_approval_writer;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM rag_approval_writer;
REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public FROM rag_approval_writer;
GRANT USAGE ON SCHEMA public TO rag_approval_writer;

-- Read-only identity/role/capability and approval/evidence/target context.
GRANT SELECT ON TABLE
    tenant, actor, role, capability, role_capability, actor_role, actor_capability,
    approval_request, approval_decision, approval_gate, gate_result,
    evidence_bundle, evidence_item, evidence_validation_record,
    release, release_candidate, config_version, config_change,
    source_registry_change, source, raw_content_grant, document, document_version,
    quarantine_record, verification_waiver, job_item, job_run,
    audit_event, reauthentication_proof, idempotency_record
TO rag_approval_writer;

-- Narrow approval/evidence writes only (triggers remain authoritative).
GRANT INSERT, UPDATE ON TABLE approval_request TO rag_approval_writer;
GRANT INSERT ON TABLE approval_decision, approval_gate TO rag_approval_writer;
GRANT INSERT ON TABLE evidence_bundle, evidence_item TO rag_approval_writer;
GRANT INSERT ON TABLE audit_event TO rag_approval_writer;
GRANT INSERT, UPDATE ON TABLE reauthentication_proof TO rag_approval_writer;
GRANT INSERT, UPDATE ON TABLE idempotency_record TO rag_approval_writer;

-- Evidence validation function is writer-only for the application roles.
REVOKE EXECUTE ON FUNCTION validate_evidence_bundle(text, text) FROM rag_app;
GRANT EXECUTE ON FUNCTION validate_evidence_bundle(text, text) TO rag_approval_writer;
GRANT EXECUTE ON FUNCTION app_current_tenant() TO rag_approval_writer;
GRANT EXECUTE ON FUNCTION app_quarantine_tenant(text, text, text) TO rag_approval_writer;

-- Gate results bound to a tenant approval remain visible even without a
-- release candidate (RLS attribution through the approval binding).
DROP POLICY IF EXISTS tenant_isolation ON gate_result;
CREATE POLICY tenant_isolation ON gate_result
    USING (
        public.app_current_tenant() IS NOT NULL AND (
            EXISTS (
                SELECT 1 FROM release_candidate rc
                WHERE rc.release_candidate_id = gate_result.candidate_id
                  AND rc.tenant_id = public.app_current_tenant()
            )
            OR EXISTS (
                SELECT 1 FROM approval_gate ag
                JOIN approval_request ar ON ar.approval_id = ag.approval_id
                WHERE ag.gate_id = gate_result.gate_id
                  AND ar.tenant_id = public.app_current_tenant()
            )
        )
    )
    WITH CHECK (
        public.app_current_tenant() IS NOT NULL AND (
            EXISTS (
                SELECT 1 FROM release_candidate rc
                WHERE rc.release_candidate_id = gate_result.candidate_id
                  AND rc.tenant_id = public.app_current_tenant()
            )
            OR EXISTS (
                SELECT 1 FROM approval_gate ag
                JOIN approval_request ar ON ar.approval_id = ag.approval_id
                WHERE ag.gate_id = gate_result.gate_id
                  AND ar.tenant_id = public.app_current_tenant()
            )
        )
    );
