-- ITER-004 Step 3 detection, alerting, dispositions and time-boxed suppression schema.

CREATE TABLE baseline_record (
    baseline_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    service text NOT NULL,
    environment text NOT NULL CHECK (environment IN ('development', 'staging', 'production')),
    version_scope jsonb NOT NULL DEFAULT '{}'::jsonb,
    workload_ref text NOT NULL,
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    approved_by text REFERENCES actor(actor_id),
    approved_at timestamptz,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved', 'superseded')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE alert_rule (
    rule_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    signal text NOT NULL,
    rule_type text NOT NULL CHECK (rule_type IN ('threshold', 'baseline', 'trend')),
    threshold_policy jsonb NOT NULL DEFAULT '{}'::jsonb,
    window_seconds integer NOT NULL CHECK (window_seconds > 0),
    severity text NOT NULL CHECK (severity IN ('critical', 'high', 'medium', 'low', 'info')),
    enabled boolean NOT NULL DEFAULT false,
    config_version_id text REFERENCES config_version(config_version_id),
    approval_id text NOT NULL REFERENCES approval_request(approval_id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE alert (
    alert_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    rule_id text NOT NULL REFERENCES alert_rule(rule_id),
    severity text NOT NULL CHECK (severity IN ('critical', 'high', 'medium', 'low', 'info')),
    service text NOT NULL,
    version_ids jsonb NOT NULL DEFAULT '{}'::jsonb,
    stage text,
    metric text NOT NULL,
    observed_value double precision NOT NULL,
    baseline_value double precision,
    baseline_id text REFERENCES baseline_record(baseline_id),
    window_start timestamptz NOT NULL,
    window_end timestamptz NOT NULL,
    runbook_link text NOT NULL,
    dedupe_key text NOT NULL,
    state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'acknowledged', 'investigating', 'resolved', 'closed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    UNIQUE (rule_id, dedupe_key, window_start)
);

CREATE TABLE alert_transition (
    transition_id text PRIMARY KEY,
    alert_id text NOT NULL REFERENCES alert(alert_id),
    from_state text NOT NULL CHECK (from_state IN ('open', 'acknowledged', 'investigating', 'resolved', 'closed')),
    to_state text NOT NULL CHECK (to_state IN ('open', 'acknowledged', 'investigating', 'resolved', 'closed')),
    actor_id text NOT NULL REFERENCES actor(actor_id),
    note text,
    occurred_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE alert_disposition (
    disposition_id text PRIMARY KEY,
    alert_id text NOT NULL REFERENCES alert(alert_id),
    label text NOT NULL CHECK (label IN ('true_positive', 'false_positive', 'benign')),
    cause_category text NOT NULL,
    reviewer_id text NOT NULL REFERENCES actor(actor_id),
    reviewed_at timestamptz NOT NULL DEFAULT now(),
    note text,
    UNIQUE (alert_id, reviewer_id)
);

CREATE TABLE alert_suppression (
    suppression_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    scope_type text NOT NULL CHECK (scope_type IN ('rule', 'service', 'alert')),
    scope_id text NOT NULL,
    rule_id text REFERENCES alert_rule(rule_id),
    alert_id text REFERENCES alert(alert_id),
    service text,
    justification text NOT NULL,
    requested_by text NOT NULL REFERENCES actor(actor_id),
    approved_by text REFERENCES actor(actor_id),
    approval_id text NOT NULL REFERENCES approval_request(approval_id),
    starts_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'scheduled' CHECK (state IN ('scheduled', 'active', 'expired', 'revoked')),
    ended_at timestamptz,
    ended_by text REFERENCES actor(actor_id),
    end_reason text,
    extended_from_suppression_id text REFERENCES alert_suppression(suppression_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (expires_at > starts_at),
    CHECK (
        (scope_type = 'rule' AND rule_id IS NOT NULL AND alert_id IS NULL AND service IS NULL AND scope_id = rule_id)
        OR (scope_type = 'alert' AND alert_id IS NOT NULL AND rule_id IS NULL AND service IS NULL AND scope_id = alert_id)
        OR (scope_type = 'service' AND service IS NOT NULL AND rule_id IS NULL AND alert_id IS NULL AND scope_id = service)
    )
);

CREATE FUNCTION enforce_alert_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'alert history records are append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER alert_transition_no_update_delete
BEFORE UPDATE OR DELETE ON alert_transition
FOR EACH ROW EXECUTE FUNCTION enforce_alert_append_only();

CREATE TRIGGER alert_disposition_no_update_delete
BEFORE UPDATE OR DELETE ON alert_disposition
FOR EACH ROW EXECUTE FUNCTION enforce_alert_append_only();

CREATE FUNCTION enforce_baseline_immutable() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'approved' AND NEW.status <> 'superseded' THEN
        RAISE EXCEPTION 'approved baselines are immutable except supersession';
    END IF;
    IF OLD.status = 'approved' AND (
        NEW.metrics IS DISTINCT FROM OLD.metrics
        OR NEW.version_scope IS DISTINCT FROM OLD.version_scope
        OR NEW.workload_ref IS DISTINCT FROM OLD.workload_ref
        OR NEW.service IS DISTINCT FROM OLD.service
        OR NEW.environment IS DISTINCT FROM OLD.environment
    ) THEN
        RAISE EXCEPTION 'approved baseline content is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER baseline_record_immutable
BEFORE UPDATE ON baseline_record
FOR EACH ROW EXECUTE FUNCTION enforce_baseline_immutable();

ALTER TABLE baseline_record ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON baseline_record
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());
ALTER TABLE alert_rule ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON alert_rule
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());
ALTER TABLE alert ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON alert
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());
ALTER TABLE alert_transition ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON alert_transition
    USING (EXISTS (SELECT 1 FROM alert a WHERE a.alert_id = alert_transition.alert_id AND a.tenant_id = public.app_current_tenant()))
    WITH CHECK (EXISTS (SELECT 1 FROM alert a WHERE a.alert_id = alert_transition.alert_id AND a.tenant_id = public.app_current_tenant()));
ALTER TABLE alert_disposition ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON alert_disposition
    USING (EXISTS (SELECT 1 FROM alert a WHERE a.alert_id = alert_disposition.alert_id AND a.tenant_id = public.app_current_tenant()))
    WITH CHECK (EXISTS (SELECT 1 FROM alert a WHERE a.alert_id = alert_disposition.alert_id AND a.tenant_id = public.app_current_tenant()));
ALTER TABLE alert_suppression ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON alert_suppression
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

GRANT SELECT, INSERT, UPDATE ON TABLE baseline_record, alert_rule, alert, alert_suppression TO rag_app;
GRANT SELECT, INSERT ON TABLE alert_transition, alert_disposition TO rag_app;
GRANT SELECT ON TABLE baseline_record, alert_rule, alert, alert_transition, alert_disposition, alert_suppression TO rag_approval_writer, rag_eval;
GRANT INSERT, UPDATE ON TABLE config_change, alert_rule, alert_suppression TO rag_approval_writer;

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



CREATE OR REPLACE FUNCTION app_attach_rule_validation_gate(
    p_approval_id text,
    p_gate_id text,
    p_environment text,
    p_result text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    req approval_request%ROWTYPE;
BEGIN
    IF p_result NOT IN ('pass', 'fail') THEN
        RAISE EXCEPTION 'validation gate result must be pass or fail';
    END IF;
    IF p_environment NOT IN ('development', 'staging', 'production') THEN
        RAISE EXCEPTION 'validation gate environment is invalid';
    END IF;
    SELECT * INTO req FROM approval_request WHERE approval_id = p_approval_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'approval request not found for validation gate';
    END IF;
    INSERT INTO gate_result (gate_id, environment, gate_type, result)
    VALUES (p_gate_id, p_environment, 'tests', p_result);
    INSERT INTO approval_gate (approval_id, gate_id)
    VALUES (p_approval_id, p_gate_id);
END;
$$;

GRANT EXECUTE ON FUNCTION app_attach_rule_validation_gate(text, text, text, text)
    TO rag_approval_writer;
