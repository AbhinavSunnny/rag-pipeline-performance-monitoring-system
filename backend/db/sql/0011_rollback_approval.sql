-- ITER-005 Step 1: rollback approval target validation and writer grants.

CREATE OR REPLACE FUNCTION app_approval_target_valid(p approval_request) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    ok boolean := false;
BEGIN
    IF p.target_type = 'config_change' THEN
        SELECT EXISTS (
            SELECT 1 FROM config_change c
            WHERE c.change_id = p.target_id
              AND c.tenant_id = p.tenant_id
              AND c.approval_id = p.approval_id
              AND c.scope_type IS NOT DISTINCT FROM (p.target_snapshot->>'scope_type')
              AND c.scope_id IS NOT DISTINCT FROM (p.target_snapshot->>'scope_id')
              AND c.config_key IS NOT DISTINCT FROM (p.target_snapshot->>'config_key')
              AND c.config_version_id IS NOT DISTINCT FROM (p.target_snapshot->>'config_version_id')
              AND c.old_digest IS NOT DISTINCT FROM (p.target_snapshot->>'old_digest')
              AND c.new_digest IS NOT DISTINCT FROM (p.target_snapshot->>'new_digest')
              AND c.environment IS NOT DISTINCT FROM (p.target_snapshot->>'environment')
        ) INTO ok;
    ELSIF p.target_type = 'source_registry_change' THEN
        SELECT EXISTS (
            SELECT 1 FROM source_registry_change r
            WHERE r.change_id = p.target_id
              AND r.approval_id = p.approval_id
              AND r.scope = p.target_snapshot->>'scope'
              AND r.tenant_id IS NOT DISTINCT FROM (p.target_snapshot->>'tenant_id')
              AND r.source_id IS NOT DISTINCT FROM (p.target_snapshot->>'source_id')
              AND r.change_type = p.target_snapshot->>'change_type'
              AND r.before_digest IS NOT DISTINCT FROM (p.target_snapshot->>'before_digest')
              AND r.after_digest IS NOT DISTINCT FROM (p.target_snapshot->>'after_digest')
              AND (
                  (r.scope = 'platform' AND p.target_snapshot->>'scope' = 'platform')
                  OR (r.scope = 'tenant' AND r.tenant_id = p.tenant_id)
              )
        ) INTO ok;
    ELSIF p.target_type = 'quarantine_record' THEN
        SELECT EXISTS (
            SELECT 1 FROM quarantine_record q
            WHERE q.quarantine_id = p.target_id
              AND q.approval_id = p.approval_id
              AND app_quarantine_tenant(q.doc_id, q.doc_version_id, q.item_id) = p.tenant_id
              AND q.doc_id IS NOT DISTINCT FROM (p.target_snapshot->>'doc_id')
              AND q.doc_version_id IS NOT DISTINCT FROM (p.target_snapshot->>'doc_version_id')
              AND q.item_id IS NOT DISTINCT FROM (p.target_snapshot->>'item_id')
              AND q.reason_code IS NOT DISTINCT FROM (p.target_snapshot->>'reason_code')
              AND p.target_snapshot->>'tenant_id' = p.tenant_id
        ) INTO ok;
    ELSIF p.target_type = 'verification_waiver' THEN
        SELECT EXISTS (
            SELECT 1 FROM verification_waiver w
            WHERE w.waiver_id = p.target_id
              AND w.tenant_id = p.tenant_id
              AND w.approval_id = p.approval_id
              AND w.release_id IS NOT DISTINCT FROM (p.target_snapshot->>'release_id')
              AND w.failed_check_ref IS NOT DISTINCT FROM (p.target_snapshot->>'failed_check_ref')
              AND w.check_type IS NOT DISTINCT FROM (p.target_snapshot->>'check_type')
              AND w.rationale IS NOT DISTINCT FROM (p.target_snapshot->>'rationale')
              AND w.granted_at = (p.target_snapshot->>'granted_at')::timestamptz
              AND w.expires_at = (p.target_snapshot->>'expires_at')::timestamptz
        ) INTO ok;
    ELSIF p.target_type = 'release' THEN
        SELECT EXISTS (
            SELECT 1 FROM release r
            WHERE r.release_id = p.target_id
              AND r.tenant_id = p.tenant_id
              AND r.approval_id = p.approval_id
              AND r.candidate_id IS NOT DISTINCT FROM (p.target_snapshot->>'candidate_id')
              AND r.environment IS NOT DISTINCT FROM (p.target_snapshot->>'environment')
              AND r.stage IS NOT DISTINCT FROM (p.target_snapshot->>'stage')
        ) INTO ok;
    ELSIF p.target_type = 'rollback_record' THEN
        SELECT EXISTS (
            SELECT 1 FROM rollback_record r
            WHERE r.rollback_id = p.target_id
              AND r.tenant_id = p.tenant_id
              AND r.approval_id = p.approval_id
              AND r.release_id IS NOT DISTINCT FROM (p.target_snapshot->>'release_id')
              AND r.target_release_id IS NOT DISTINCT FROM (p.target_snapshot->>'target_release_id')
        ) INTO ok;
    ELSIF p.target_type = 'raw_content_grant' THEN
        SELECT EXISTS (
            SELECT 1 FROM raw_content_grant g
            WHERE g.grant_id = p.target_id
              AND g.tenant_id = p.tenant_id
              AND g.approval_id = p.approval_id
              AND g.actor_id IS NOT DISTINCT FROM (p.target_snapshot->>'actor_id')
              AND g.scope_type IS NOT DISTINCT FROM (p.target_snapshot->>'scope_type')
              AND g.scope_id IS NOT DISTINCT FROM (p.target_snapshot->>'scope_id')
              AND g.purpose IS NOT DISTINCT FROM (p.target_snapshot->>'purpose')
              AND g.expires_at = (p.target_snapshot->>'expires_at')::timestamptz
        ) INTO ok;
    ELSIF p.target_type = 'document' THEN
        SELECT EXISTS (
            SELECT 1 FROM document d
            WHERE d.doc_id = p.target_id
              AND d.tenant_id = p.tenant_id
              AND d.data_classification IS NOT DISTINCT FROM (p.target_snapshot->>'data_classification')
              AND d.source_id IS NOT DISTINCT FROM (p.target_snapshot->>'source_id')
              AND d.source_page_id IS NOT DISTINCT FROM (p.target_snapshot->>'source_page_id')
              AND d.title IS NOT DISTINCT FROM (p.target_snapshot->>'title')
              AND d.doc_type IS NOT DISTINCT FROM (p.target_snapshot->>'doc_type')
        ) INTO ok;
    ELSIF p.target_type = 'source' THEN
        SELECT EXISTS (
            SELECT 1 FROM source s
            WHERE s.source_id = p.target_id
              AND s.scope = p.target_snapshot->>'scope'
              AND s.tenant_id IS NOT DISTINCT FROM (p.target_snapshot->>'tenant_id')
              AND s.name IS NOT DISTINCT FROM (p.target_snapshot->>'name')
              AND s.canonical_location IS NOT DISTINCT FROM (p.target_snapshot->>'canonical_location')
              AND s.pinned_policy IS NOT DISTINCT FROM (p.target_snapshot->>'pinned_policy')
              AND s.licence_spdx IS NOT DISTINCT FROM (p.target_snapshot->>'licence_spdx')
              AND ((s.scope = 'platform' AND s.tenant_id IS NULL) OR (s.scope = 'tenant' AND s.tenant_id = p.tenant_id))
        ) INTO ok;
    ELSIF p.target_type = 'alert_suppression' THEN
        SELECT EXISTS (
            SELECT 1 FROM alert_suppression s
            WHERE s.suppression_id = p.target_id
              AND s.tenant_id = p.tenant_id
              AND s.approval_id = p.approval_id
              AND s.scope_type IS NOT DISTINCT FROM (p.target_snapshot->>'scope_type')
              AND s.scope_id IS NOT DISTINCT FROM (p.target_snapshot->>'scope_id')
              AND s.rule_id IS NOT DISTINCT FROM (p.target_snapshot->>'rule_id')
              AND s.alert_id IS NOT DISTINCT FROM (p.target_snapshot->>'alert_id')
              AND s.service IS NOT DISTINCT FROM (p.target_snapshot->>'service')
              AND s.justification IS NOT DISTINCT FROM (p.target_snapshot->>'justification')
              AND s.starts_at = (p.target_snapshot->>'starts_at')::timestamptz
              AND s.expires_at = (p.target_snapshot->>'expires_at')::timestamptz
        ) INTO ok;
    ELSE
        ok := false;
    END IF;
    RETURN COALESCE(ok, false);
END;
$$;

GRANT INSERT, UPDATE ON TABLE rollback_record TO rag_approval_writer;
GRANT INSERT ON TABLE deployment_event TO rag_approval_writer;
GRANT INSERT, UPDATE ON TABLE release TO rag_approval_writer;
