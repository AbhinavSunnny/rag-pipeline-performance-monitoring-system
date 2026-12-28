-- ITER-005 Step 1 retention_policy schema from approved data model 0.6.

CREATE TABLE retention_policy (
    policy_id text PRIMARY KEY,
    tenant_id text REFERENCES tenant(tenant_id),
    data_class text NOT NULL,
    duration_value integer NOT NULL CHECK (duration_value > 0),
    duration_unit text NOT NULL,
    source text NOT NULL CHECK (source IN ('proposed_default', 'configurable', 'governance_required')),
    status text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'approved')),
    approved_by text REFERENCES actor(actor_id),
    approved_at timestamptz,
    approval_id text REFERENCES approval_request(approval_id),
    notes text,
    CHECK ((tenant_id IS NULL AND status = 'proposed') OR tenant_id IS NOT NULL)
);

ALTER TABLE retention_policy ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON retention_policy
    USING (tenant_id IS NULL OR tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

GRANT SELECT, INSERT, UPDATE ON TABLE retention_policy TO rag_app;
GRANT INSERT, UPDATE ON TABLE retention_policy TO rag_approval_writer;
GRANT SELECT ON TABLE retention_policy TO rag_approval_writer, rag_eval;
