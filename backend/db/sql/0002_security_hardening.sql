-- ITER-003 Step 2 security hardening migration 0002.
-- Additive corrections only; migration 0001 is not rewritten.

-- 1. Explicit platform/tenant scope for source registry changes.
ALTER TABLE source_registry_change ADD COLUMN scope text NOT NULL DEFAULT 'tenant';
ALTER TABLE source_registry_change ADD COLUMN tenant_id text REFERENCES tenant(tenant_id);
ALTER TABLE source_registry_change
    ADD CONSTRAINT source_registry_change_scope_check
    CHECK ((scope = 'platform' AND tenant_id IS NULL) OR (scope = 'tenant' AND tenant_id IS NOT NULL))
    NOT VALID;

-- 2. Binding v2, canonical payload and material target snapshot.
ALTER TABLE approval_request ADD COLUMN binding_version integer NOT NULL DEFAULT 1;
ALTER TABLE approval_request ADD COLUMN binding_canonical text;
ALTER TABLE approval_request ADD COLUMN target_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb;

-- 3. Reauthentication proofs and evidence validation records.
CREATE TABLE reauthentication_proof (
    proof_id text PRIMARY KEY,
    token_hash text NOT NULL UNIQUE,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    actor_id text NOT NULL REFERENCES actor(actor_id),
    session_id text NOT NULL,
    purpose text NOT NULL,
    issued_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    used_by_decision_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (expires_at > issued_at)
);
CREATE INDEX reauthentication_proof_tenant_actor_idx
    ON reauthentication_proof (tenant_id, actor_id);

ALTER TABLE approval_decision ADD COLUMN reauth_proof_id text;
ALTER TABLE approval_decision
    ADD CONSTRAINT approval_decision_reauth_proof_fk
    FOREIGN KEY (reauth_proof_id) REFERENCES reauthentication_proof(proof_id);

CREATE TABLE evidence_validation_record (
    validation_id text PRIMARY KEY,
    bundle_id text NOT NULL UNIQUE REFERENCES evidence_bundle(bundle_id),
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    validated_by text NOT NULL REFERENCES actor(actor_id),
    validated_at timestamptz NOT NULL DEFAULT now(),
    item_count integer NOT NULL CHECK (item_count > 0),
    result text NOT NULL CHECK (result = 'pass')
);

-- 4. Tenant/current-context helpers.
CREATE OR REPLACE FUNCTION app_current_tenant() RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT NULLIF(current_setting('app.tenant_id', true), '')
$$;

CREATE OR REPLACE FUNCTION app_quarantine_tenant(
    p_doc_id text, p_doc_version_id text, p_item_id text
) RETURNS text
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    tenants text[];
BEGIN
    SELECT array_agg(DISTINCT t) INTO tenants
    FROM (
        SELECT d.tenant_id AS t
        FROM document d
        WHERE p_doc_id IS NOT NULL AND d.doc_id = p_doc_id
        UNION ALL
        SELECT dv.tenant_id
        FROM document_version dv
        WHERE p_doc_version_id IS NOT NULL AND dv.doc_version_id = p_doc_version_id
        UNION ALL
        SELECT jr.tenant_id
        FROM job_item ji JOIN job_run jr ON jr.job_id = ji.job_id
        WHERE p_item_id IS NOT NULL AND ji.item_id = p_item_id
    ) s
    WHERE t IS NOT NULL;
    IF tenants IS NULL OR array_length(tenants, 1) <> 1 THEN
        RETURN NULL;
    END IF;
    RETURN tenants[1];
END;
$$;

-- 5. Approval binding and target integrity helpers.
CREATE OR REPLACE FUNCTION app_approval_binding_ok(p approval_request) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    ok boolean;
BEGIN
    IF p.binding_version <> 2 OR p.binding_canonical IS NULL THEN
        RETURN false;
    END IF;
    SELECT encode(sha256(convert_to(p.binding_canonical, 'UTF8')), 'hex') = p.binding_digest
    INTO ok;
    RETURN COALESCE(ok, false);
END;
$$;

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
    ELSE
        ok := false;
    END IF;
    RETURN COALESCE(ok, false);
END;
$$;

CREATE OR REPLACE FUNCTION app_approval_can_approve(p approval_request) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    approval_count integer;
    gate_failed integer;
    gate_count integer;
    role_row record;
    decision_row record;
    proof_row reauthentication_proof%ROWTYPE;
BEGIN
    IF NOT app_approval_binding_ok(p) THEN
        RETURN false;
    END IF;
    IF p.expires_at <= clock_timestamp() THEN
        RETURN false;
    END IF;
    IF NOT app_approval_target_valid(p) THEN
        RETURN false;
    END IF;
    IF EXISTS (
        SELECT 1 FROM approval_decision
        WHERE approval_id = p.approval_id
          AND (decision = 'reject' OR approver_id = p.requested_by)
    ) THEN
        RETURN false;
    END IF;
    SELECT count(DISTINCT approver_id) INTO approval_count
    FROM approval_decision
    WHERE approval_id = p.approval_id AND decision = 'approve';
    IF approval_count < p.required_approvals THEN
        RETURN false;
    END IF;
    FOR role_row IN
        SELECT jsonb_array_elements_text(p.required_roles) AS required_role
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM approval_decision d
            WHERE d.approval_id = p.approval_id
              AND d.decision = 'approve'
              AND d.approver_role = role_row.required_role
        ) THEN
            RETURN false;
        END IF;
    END LOOP;
    FOR decision_row IN
        SELECT * FROM approval_decision
        WHERE approval_id = p.approval_id AND decision = 'approve'
    LOOP
        IF decision_row.reauth_proof_id IS NULL THEN
            RETURN false;
        END IF;
        SELECT * INTO proof_row FROM reauthentication_proof
        WHERE proof_id = decision_row.reauth_proof_id;
        IF NOT FOUND THEN
            RETURN false;
        END IF;
        IF proof_row.tenant_id <> p.tenant_id
           OR proof_row.actor_id <> decision_row.approver_id
           OR proof_row.used_at IS NULL
           OR proof_row.used_by_decision_id IS DISTINCT FROM decision_row.decision_id
           OR proof_row.purpose <> format(
               'approval:%s:%s:%s:%s', p.approval_id, p.action_type, p.target_type, p.target_id
           ) THEN
            RETURN false;
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM actor a
            WHERE a.actor_id = decision_row.approver_id AND a.tenant_id = p.tenant_id
        ) THEN
            RETURN false;
        END IF;
    END LOOP;
    SELECT count(*) INTO gate_failed
    FROM approval_gate ag JOIN gate_result gr ON gr.gate_id = ag.gate_id
    WHERE ag.approval_id = p.approval_id AND gr.result <> 'pass';
    SELECT count(*) INTO gate_count
    FROM approval_gate WHERE approval_id = p.approval_id;
    IF gate_failed > 0 THEN
        RETURN false;
    END IF;
    IF p.action_type IN (
        'production_release', 'rollback', 'config_change', 'source_registry_change'
    ) AND gate_count = 0 THEN
        RETURN false;
    END IF;
    RETURN true;
END;
$$;

-- 6. Approval request/decision/gate/evidence guards.
CREATE OR REPLACE FUNCTION approval_request_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'pending' THEN
            RAISE EXCEPTION 'approval requests must start in pending state';
        END IF;
        IF NOT app_approval_binding_ok(NEW) THEN
            RAISE EXCEPTION 'approval binding digest/canonical payload is invalid';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.approval_id <> OLD.approval_id
       OR NEW.tenant_id <> OLD.tenant_id
       OR NEW.action_type <> OLD.action_type
       OR NEW.target_type <> OLD.target_type
       OR NEW.target_id <> OLD.target_id
       OR NEW.environment IS DISTINCT FROM OLD.environment
       OR NEW.release_candidate_id IS DISTINCT FROM OLD.release_candidate_id
       OR NEW.proposed_action IS DISTINCT FROM OLD.proposed_action
       OR NEW.evidence_bundle_id IS DISTINCT FROM OLD.evidence_bundle_id
       OR NEW.required_approvals <> OLD.required_approvals
       OR NEW.required_roles IS DISTINCT FROM OLD.required_roles
       OR NEW.approval_policy_version <> OLD.approval_policy_version
       OR NEW.binding_digest <> OLD.binding_digest
       OR NEW.binding_version <> OLD.binding_version
       OR NEW.binding_canonical IS DISTINCT FROM OLD.binding_canonical
       OR NEW.target_snapshot IS DISTINCT FROM OLD.target_snapshot
       OR NEW.requested_by <> OLD.requested_by
       OR NEW.requested_at <> OLD.requested_at
       OR NEW.expires_at <> OLD.expires_at THEN
        RAISE EXCEPTION 'approval binding fields are immutable';
    END IF;
    IF NEW.state <> OLD.state THEN
        IF OLD.state = 'pending' AND NEW.state IN (
            'approved', 'rejected', 'expired', 'withdrawn', 'invalidated'
        ) THEN
            IF NEW.state = 'approved' THEN
                IF NOT app_approval_can_approve(NEW) THEN
                    RAISE EXCEPTION 'approval state transition to approved failed checks';
                END IF;
            END IF;
        ELSIF OLD.state = 'approved' AND NEW.state = 'invalidated' THEN
            NULL;
        ELSE
            RAISE EXCEPTION 'invalid approval state transition';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER approval_request_insert_guard
    BEFORE INSERT ON approval_request
    FOR EACH ROW EXECUTE FUNCTION approval_request_guard();
CREATE TRIGGER approval_request_update_guard
    BEFORE UPDATE ON approval_request
    FOR EACH ROW EXECUTE FUNCTION approval_request_guard();

CREATE OR REPLACE FUNCTION approval_decision_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    req approval_request%ROWTYPE;
    proof_row reauthentication_proof%ROWTYPE;
BEGIN
    SELECT * INTO req FROM approval_request WHERE approval_id = NEW.approval_id;
    IF NOT FOUND OR req.state <> 'pending' THEN
        RAISE EXCEPTION 'decisions require a pending approval request';
    END IF;
    IF NEW.approver_id = req.requested_by THEN
        RAISE EXCEPTION 'requester cannot decide own approval request';
    END IF;
    IF NEW.reauth_proof_id IS NULL THEN
        RAISE EXCEPTION 'reauth proof is required for an approval decision';
    END IF;
    SELECT * INTO proof_row FROM reauthentication_proof
    WHERE proof_id = NEW.reauth_proof_id;
    IF NOT FOUND
       OR proof_row.tenant_id <> req.tenant_id
       OR proof_row.actor_id <> NEW.approver_id
       OR proof_row.used_at IS NULL
       OR proof_row.used_by_decision_id IS DISTINCT FROM NEW.decision_id
       OR proof_row.purpose <> format(
           'approval:%s:%s:%s:%s', req.approval_id, req.action_type, req.target_type, req.target_id
       ) THEN
        RAISE EXCEPTION 'reauth proof does not match this decision';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM actor a
        WHERE a.actor_id = NEW.approver_id AND a.tenant_id = req.tenant_id
    ) THEN
        RAISE EXCEPTION 'approver does not belong to approval tenant';
    END IF;
    IF jsonb_array_length(req.required_roles) > 0 THEN
        IF NEW.approver_role IS NULL OR NOT EXISTS (
            SELECT 1 FROM jsonb_array_elements_text(req.required_roles) x
            WHERE x = NEW.approver_role
        ) THEN
            RAISE EXCEPTION 'approver role is not one of the required roles';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM actor_role ar
            WHERE ar.actor_id = NEW.approver_id
              AND ar.role_code = NEW.approver_role
              AND ar.revoked_at IS NULL
              AND ar.scope_type = 'tenant' AND ar.scope_id = req.tenant_id
        ) THEN
            RAISE EXCEPTION 'approver does not hold required role in tenant scope';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER approval_decision_insert_guard
    BEFORE INSERT ON approval_decision
    FOR EACH ROW EXECUTE FUNCTION approval_decision_guard();

CREATE OR REPLACE FUNCTION approval_gate_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    req_state text;
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        RAISE EXCEPTION 'approval gates are immutable and cannot be deleted or rebound';
    END IF;
    SELECT state INTO req_state FROM approval_request WHERE approval_id = NEW.approval_id;
    IF NOT FOUND OR req_state <> 'pending' THEN
        RAISE EXCEPTION 'gates can only be bound to a pending approval request';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER approval_gate_insert_guard
    BEFORE INSERT ON approval_gate
    FOR EACH ROW EXECUTE FUNCTION approval_gate_guard();
CREATE TRIGGER approval_gate_no_update_delete
    BEFORE UPDATE OR DELETE ON approval_gate
    FOR EACH ROW EXECUTE FUNCTION approval_gate_guard();

CREATE OR REPLACE FUNCTION gate_result_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        RAISE EXCEPTION 'gate results are append-only';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER gate_result_no_update_delete
    BEFORE UPDATE OR DELETE ON gate_result
    FOR EACH ROW EXECUTE FUNCTION gate_result_guard();

CREATE OR REPLACE FUNCTION approval_decision_no_delete() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'approval decisions are append-only';
END;
$$;

CREATE TRIGGER approval_decision_no_delete
    BEFORE DELETE ON approval_decision
    FOR EACH ROW EXECUTE FUNCTION approval_decision_no_delete();

CREATE OR REPLACE FUNCTION audit_head_anchor_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        RAISE EXCEPTION 'audit anchors are immutable and cannot be deleted';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER audit_head_anchor_guard
    BEFORE UPDATE OR DELETE ON audit_head_anchor
    FOR EACH ROW EXECUTE FUNCTION audit_head_anchor_guard();

CREATE OR REPLACE FUNCTION audit_outbox_tenant_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.payload->>'tenant_id' IS DISTINCT FROM NEW.tenant_id THEN
        RAISE EXCEPTION 'outbox payload tenant_id must match outbox row tenant_id';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER audit_outbox_tenant_guard
    BEFORE INSERT OR UPDATE ON audit_outbox
    FOR EACH ROW EXECUTE FUNCTION audit_outbox_tenant_guard();

CREATE OR REPLACE FUNCTION reauthentication_proof_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'reauthentication proofs are append-only';
    END IF;
    IF NEW.token_hash <> OLD.token_hash
       OR NEW.tenant_id <> OLD.tenant_id
       OR NEW.actor_id <> OLD.actor_id
       OR NEW.session_id <> OLD.session_id
       OR NEW.purpose <> OLD.purpose
       OR NEW.issued_at <> OLD.issued_at
       OR NEW.expires_at <> OLD.expires_at THEN
        RAISE EXCEPTION 'reauthentication proof binding fields are immutable';
    END IF;
    IF OLD.used_at IS NOT NULL AND (
        NEW.used_at IS DISTINCT FROM OLD.used_at
        OR NEW.used_by_decision_id IS DISTINCT FROM OLD.used_by_decision_id
    ) THEN
        RAISE EXCEPTION 'reauthentication proof is single-use';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER reauthentication_proof_guard
    BEFORE UPDATE OR DELETE ON reauthentication_proof
    FOR EACH ROW EXECUTE FUNCTION reauthentication_proof_guard();

-- 7. Evidence validation function and guards.
CREATE OR REPLACE FUNCTION evidence_item_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'evidence items cannot be deleted';
    END IF;
    IF TG_OP = 'INSERT' THEN
        NEW.validated := false;
        NEW.validated_at := NULL;
        RETURN NEW;
    END IF;
    IF OLD.validated THEN
        RAISE EXCEPTION 'validated evidence items are immutable';
    END IF;
    IF NEW.item_type IS DISTINCT FROM OLD.item_type
       OR NEW.bundle_id IS DISTINCT FROM OLD.bundle_id
       OR NEW.ref_type IS DISTINCT FROM OLD.ref_type
       OR NEW.ref_id IS DISTINCT FROM OLD.ref_id
       OR NEW.stored_object_key IS DISTINCT FROM OLD.stored_object_key
       OR NEW.digest IS DISTINCT FROM OLD.digest THEN
        RAISE EXCEPTION 'evidence item reference fields are immutable';
    END IF;
    IF NEW.validated AND NOT EXISTS (
        SELECT 1 FROM evidence_validation_record evr WHERE evr.bundle_id = NEW.bundle_id
    ) THEN
        RAISE EXCEPTION 'evidence item validation requires a validation record';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER evidence_item_guard
    BEFORE INSERT OR UPDATE OR DELETE ON evidence_item
    FOR EACH ROW EXECUTE FUNCTION evidence_item_guard();

CREATE OR REPLACE FUNCTION evidence_bundle_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    evr evidence_validation_record%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'evidence bundles cannot be deleted';
    END IF;
    IF NEW.bundle_id <> OLD.bundle_id OR NEW.tenant_id <> OLD.tenant_id THEN
        RAISE EXCEPTION 'evidence bundle identity fields are immutable';
    END IF;
    IF OLD.completeness_state = 'validated' THEN
        RAISE EXCEPTION 'validated evidence bundles are immutable';
    END IF;
    IF NEW.completeness_state = 'validated' THEN
        SELECT * INTO evr FROM evidence_validation_record WHERE bundle_id = NEW.bundle_id;
        IF NOT FOUND
           OR evr.tenant_id <> NEW.tenant_id
           OR evr.result <> 'pass'
           OR evr.item_count <> (
               SELECT count(*) FROM evidence_item WHERE bundle_id = NEW.bundle_id
           ) THEN
            RAISE EXCEPTION 'evidence bundle validation record is required and must match items';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER evidence_bundle_guard
    BEFORE UPDATE OR DELETE ON evidence_bundle
    FOR EACH ROW EXECUTE FUNCTION evidence_bundle_guard();

CREATE OR REPLACE FUNCTION evidence_validation_record_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'evidence validation records are append-only';
END;
$$;

CREATE TRIGGER evidence_validation_record_guard
    BEFORE UPDATE OR DELETE ON evidence_validation_record
    FOR EACH ROW EXECUTE FUNCTION evidence_validation_record_guard();

CREATE OR REPLACE FUNCTION validate_evidence_bundle(
    p_bundle_id text, p_validated_by text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    b evidence_bundle%ROWTYPE;
    act actor%ROWTYPE;
    item record;
    item_count integer;
    ref_ok boolean;
    tenant_ctx text;
BEGIN
    tenant_ctx := app_current_tenant();
    IF tenant_ctx IS NULL THEN
        RAISE EXCEPTION 'tenant context is required to validate evidence';
    END IF;
    SELECT * INTO b FROM evidence_bundle WHERE bundle_id = p_bundle_id FOR UPDATE;
    IF NOT FOUND OR b.tenant_id IS DISTINCT FROM tenant_ctx THEN
        RAISE EXCEPTION 'evidence bundle not found in tenant context';
    END IF;
    IF b.completeness_state = 'validated' THEN
        RETURN;
    END IF;
    SELECT * INTO act FROM actor WHERE actor_id = p_validated_by;
    IF NOT FOUND OR act.tenant_id <> b.tenant_id THEN
        RAISE EXCEPTION 'validated_by actor does not belong to evidence tenant';
    END IF;
    SELECT count(*) INTO item_count FROM evidence_item WHERE bundle_id = p_bundle_id;
    IF item_count = 0 THEN
        RAISE EXCEPTION 'evidence bundle has no evidence items';
    END IF;
    FOR item IN SELECT * FROM evidence_item WHERE bundle_id = p_bundle_id LOOP
        IF item.stored_object_key IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM stored_object so WHERE so.object_key = item.stored_object_key
        ) THEN
            RAISE EXCEPTION 'evidence item stored object does not exist';
        END IF;
        ref_ok := false;
        IF item.ref_type = 'audit_event' THEN
            SELECT EXISTS (SELECT 1 FROM audit_event WHERE event_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'approval_request' THEN
            SELECT EXISTS (SELECT 1 FROM approval_request WHERE approval_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'config_change' THEN
            SELECT EXISTS (SELECT 1 FROM config_change WHERE change_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'source_registry_change' THEN
            SELECT EXISTS (SELECT 1 FROM source_registry_change WHERE change_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'document' THEN
            SELECT EXISTS (SELECT 1 FROM document WHERE doc_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'document_version' THEN
            SELECT EXISTS (SELECT 1 FROM document_version WHERE doc_version_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'release' THEN
            SELECT EXISTS (SELECT 1 FROM release WHERE release_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'verification_waiver' THEN
            SELECT EXISTS (SELECT 1 FROM verification_waiver WHERE waiver_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'quarantine_record' THEN
            SELECT EXISTS (SELECT 1 FROM quarantine_record WHERE quarantine_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'stored_object' THEN
            SELECT EXISTS (SELECT 1 FROM stored_object WHERE object_key = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'release_candidate' THEN
            SELECT EXISTS (SELECT 1 FROM release_candidate WHERE release_candidate_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'source' THEN
            SELECT EXISTS (SELECT 1 FROM source WHERE source_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'evidence_bundle' THEN
            SELECT EXISTS (SELECT 1 FROM evidence_bundle WHERE bundle_id = item.ref_id) INTO ref_ok;
        ELSE
            RAISE EXCEPTION 'unsupported evidence reference type';
        END IF;
        IF NOT ref_ok THEN
            RAISE EXCEPTION 'evidence item reference does not exist';
        END IF;
    END LOOP;
    INSERT INTO evidence_validation_record (
        validation_id, bundle_id, tenant_id, validated_by, validated_at, item_count, result
    ) VALUES (
        'evval_' || md5(random()::text || clock_timestamp()::text),
        p_bundle_id, b.tenant_id, p_validated_by, now(), item_count, 'pass'
    );
    UPDATE evidence_item
    SET validated = true, validated_at = now()
    WHERE bundle_id = p_bundle_id;
    UPDATE evidence_bundle
    SET completeness_state = 'validated', validated_at = now(), validated_by = p_validated_by
    WHERE bundle_id = p_bundle_id;
END;
$$;

REVOKE ALL ON FUNCTION validate_evidence_bundle(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION validate_evidence_bundle(text, text) TO rag_app;

-- 8. Strengthened AM-01 and application guards.
CREATE OR REPLACE FUNCTION enforce_quarantine_release() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    req approval_request%ROWTYPE;
    ev evidence_bundle%ROWTYPE;
    derived_tenant text;
BEGIN
    IF NEW.state = 'released' THEN
        IF NEW.approval_id IS NULL THEN
            RAISE EXCEPTION 'quarantine release requires an approval request';
        END IF;
        SELECT * INTO req FROM approval_request WHERE approval_id = NEW.approval_id;
        derived_tenant := app_quarantine_tenant(NEW.doc_id, NEW.doc_version_id, NEW.item_id);
        IF derived_tenant IS NULL OR derived_tenant <> req.tenant_id THEN
            RAISE EXCEPTION 'quarantine release approval tenant does not match quarantine record';
        END IF;
        IF req.action_type <> 'quarantine_release'
           OR req.target_type <> 'quarantine_record'
           OR req.target_id <> NEW.quarantine_id
           OR req.state <> 'approved'
           OR req.expires_at <= clock_timestamp()
           OR NOT app_approval_binding_ok(req)
           OR NOT app_approval_target_valid(req) THEN
            RAISE EXCEPTION 'quarantine release requires a valid approved binding';
        END IF;
        IF req.evidence_bundle_id IS NULL THEN
            RAISE EXCEPTION 'quarantine release requires validated evidence bundle';
        END IF;
        SELECT * INTO ev FROM evidence_bundle WHERE bundle_id = req.evidence_bundle_id;
        IF NOT FOUND
           OR ev.tenant_id <> req.tenant_id
           OR ev.completeness_state <> 'validated'
           OR NOT EXISTS (
               SELECT 1 FROM evidence_validation_record evr
               WHERE evr.bundle_id = ev.bundle_id
                 AND evr.tenant_id = req.tenant_id
                 AND evr.result = 'pass'
           ) THEN
            RAISE EXCEPTION 'quarantine release requires validated evidence bundle';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION enforce_verification_waiver_active() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    req approval_request%ROWTYPE;
BEGIN
    IF NEW.state = 'active' THEN
        IF NEW.approval_id IS NULL THEN
            RAISE EXCEPTION 'active verification waiver requires an approval request';
        END IF;
        SELECT * INTO req FROM approval_request WHERE approval_id = NEW.approval_id;
        IF NOT FOUND
           OR req.tenant_id <> NEW.tenant_id
           OR req.action_type <> 'verification_waiver'
           OR req.target_type <> 'verification_waiver'
           OR req.target_id <> NEW.waiver_id
           OR req.state <> 'approved'
           OR req.expires_at <= clock_timestamp()
           OR NOT app_approval_binding_ok(req)
           OR NOT app_approval_target_valid(req) THEN
            RAISE EXCEPTION 'active verification waiver requires a valid approved binding';
        END IF;
        IF NEW.expires_at <= clock_timestamp() THEN
            RAISE EXCEPTION 'verification waiver is expired';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM release r
            WHERE r.release_id = NEW.release_id AND r.tenant_id = NEW.tenant_id
        ) THEN
            RAISE EXCEPTION 'verification waiver release belongs to another tenant';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION enforce_approved_change_application() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    req approval_request%ROWTYPE;
BEGIN
    IF NEW.state IS DISTINCT FROM 'applied' THEN
        RETURN NEW;
    END IF;
    IF NEW.approval_id IS NULL THEN
        RAISE EXCEPTION 'applied change requires an approval request';
    END IF;
    SELECT * INTO req FROM approval_request WHERE approval_id = NEW.approval_id;
    IF NOT FOUND
       OR req.approval_id <> NEW.approval_id
       OR req.state <> 'approved'
       OR req.expires_at <= clock_timestamp()
       OR NOT app_approval_binding_ok(req)
       OR NOT app_approval_target_valid(req) THEN
        RAISE EXCEPTION 'applied change requires a valid approved binding';
    END IF;
    IF TG_TABLE_NAME = 'config_change' THEN
        IF req.tenant_id <> NEW.tenant_id
           OR req.action_type <> 'config_change'
           OR req.target_type <> 'config_change'
           OR req.target_id <> NEW.change_id THEN
            RAISE EXCEPTION 'config change approval binding mismatch';
        END IF;
    ELSIF TG_TABLE_NAME = 'source_registry_change' THEN
        IF req.target_type <> 'source_registry_change'
           OR req.target_id <> NEW.change_id
           OR req.action_type NOT IN ('source_registry_change', 'corpus_change') THEN
            RAISE EXCEPTION 'source registry change approval binding mismatch';
        END IF;
        IF NEW.scope = 'tenant' AND req.tenant_id <> NEW.tenant_id THEN
            RAISE EXCEPTION 'source registry change tenant mismatch';
        END IF;
        IF NEW.scope = 'platform' AND req.target_snapshot->>'scope' <> 'platform' THEN
            RAISE EXCEPTION 'platform source registry change requires explicit platform scope';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

-- 9. RLS on every tenant-owned table (direct, child and platform-aware).
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'tenant', 'actor', 'knowledge_base', 'raw_content_grant', 'artifact',
        'config_version', 'workflow_run', 'job_run', 'idempotency_record',
        'dead_letter_record', 'document', 'document_version', 'chunk', 'index_version',
        'release_candidate', 'evidence_bundle', 'approval_request', 'config_change',
        'release', 'verification_waiver', 'audit_event', 'audit_head_anchor',
        'audit_verification_run', 'audit_outbox', 'reauthentication_proof'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_read ON %I', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_write ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I USING (tenant_id = public.app_current_tenant()) WITH CHECK (tenant_id = public.app_current_tenant())',
            t
        );
    END LOOP;

    FOREACH t IN ARRAY ARRAY['source', 'stored_object', 'source_registry_change']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_read ON %I', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_insert ON %I', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_update ON %I', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_delete ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_read ON %I FOR SELECT USING (public.app_current_tenant() IS NOT NULL AND (scope = ''platform'' OR tenant_id = public.app_current_tenant()))',
            t
        );
        EXECUTE format(
            'CREATE POLICY tenant_insert ON %I FOR INSERT WITH CHECK (public.app_current_tenant() IS NOT NULL AND scope = ''tenant'' AND tenant_id = public.app_current_tenant())',
            t
        );
        EXECUTE format(
            'CREATE POLICY tenant_update ON %I FOR UPDATE USING (public.app_current_tenant() IS NOT NULL AND scope = ''tenant'' AND tenant_id = public.app_current_tenant()) WITH CHECK (public.app_current_tenant() IS NOT NULL AND scope = ''tenant'' AND tenant_id = public.app_current_tenant())',
            t
        );
        EXECUTE format(
            'CREATE POLICY tenant_delete ON %I FOR DELETE USING (public.app_current_tenant() IS NOT NULL AND scope = ''tenant'' AND tenant_id = public.app_current_tenant())',
            t
        );
    END LOOP;
END $$;

-- Child-table RLS policies: all fail closed when app.tenant_id is unset.
CREATE OR REPLACE FUNCTION apply_child_rls(p_table text, p_expression text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', p_table);
    EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', p_table);
    EXECUTE format(
        'CREATE POLICY tenant_isolation ON %I USING (public.app_current_tenant() IS NOT NULL AND (%s)) WITH CHECK (public.app_current_tenant() IS NOT NULL AND (%s))',
        p_table, p_expression, p_expression
    );
END;
$$;

SELECT apply_child_rls(
    'actor_role',
    'EXISTS (SELECT 1 FROM actor a WHERE a.actor_id = actor_role.actor_id AND a.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'actor_capability',
    'EXISTS (SELECT 1 FROM actor a WHERE a.actor_id = actor_capability.actor_id AND a.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'kb_access_grant',
    'EXISTS (SELECT 1 FROM knowledge_base kb WHERE kb.kb_id = kb_access_grant.kb_id AND kb.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'document_kb',
    'EXISTS (SELECT 1 FROM document d WHERE d.doc_id = document_kb.doc_id AND d.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'job_item',
    'EXISTS (SELECT 1 FROM job_run jr WHERE jr.job_id = job_item.job_id AND jr.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'job_stage',
    'EXISTS (SELECT 1 FROM job_run jr WHERE jr.job_id = job_stage.job_id AND jr.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'workflow_step',
    'EXISTS (SELECT 1 FROM workflow_run wr WHERE wr.workflow_id = workflow_step.workflow_id AND wr.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'embedding',
    'EXISTS (SELECT 1 FROM chunk c WHERE c.chunk_id = embedding.chunk_id AND c.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'index_version_chunk',
    'EXISTS (SELECT 1 FROM index_version iv WHERE iv.index_version_id = index_version_chunk.index_version_id AND iv.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'approval_decision',
    'EXISTS (SELECT 1 FROM approval_request ar WHERE ar.approval_id = approval_decision.approval_id AND ar.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'approval_gate',
    'EXISTS (SELECT 1 FROM approval_request ar WHERE ar.approval_id = approval_gate.approval_id AND ar.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'evidence_item',
    'EXISTS (SELECT 1 FROM evidence_bundle eb WHERE eb.bundle_id = evidence_item.bundle_id AND eb.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'evidence_validation_record',
    'EXISTS (SELECT 1 FROM evidence_bundle eb WHERE eb.bundle_id = evidence_validation_record.bundle_id AND eb.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'gate_result',
    'EXISTS (SELECT 1 FROM release_candidate rc WHERE rc.release_candidate_id = gate_result.candidate_id AND rc.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'quarantine_record',
    'public.app_quarantine_tenant(doc_id, doc_version_id, item_id) = public.app_current_tenant()'
);
SELECT apply_child_rls(
    'source_version',
    'EXISTS (SELECT 1 FROM source s WHERE s.source_id = source_version.source_id AND s.scope = ''platform'') OR EXISTS (SELECT 1 FROM source s WHERE s.source_id = source_version.source_id AND s.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'source_page',
    'EXISTS (SELECT 1 FROM source s WHERE s.source_id = source_page.source_id AND s.scope = ''platform'') OR EXISTS (SELECT 1 FROM source s WHERE s.source_id = source_page.source_id AND s.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'snapshot',
    'EXISTS (SELECT 1 FROM source s WHERE s.source_id = snapshot.source_id AND s.scope = ''platform'') OR EXISTS (SELECT 1 FROM source s WHERE s.source_id = snapshot.source_id AND s.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'snapshot_page',
    'EXISTS (SELECT 1 FROM snapshot sn JOIN source s ON s.source_id = sn.source_id WHERE sn.snapshot_id = snapshot_page.snapshot_id AND s.scope = ''platform'') OR EXISTS (SELECT 1 FROM snapshot sn JOIN source s ON s.source_id = sn.source_id WHERE sn.snapshot_id = snapshot_page.snapshot_id AND s.tenant_id = public.app_current_tenant())'
);
SELECT apply_child_rls(
    'snapshot_diff',
    'EXISTS (SELECT 1 FROM source s WHERE s.source_id = snapshot_diff.source_id AND s.scope = ''platform'') OR EXISTS (SELECT 1 FROM source s WHERE s.source_id = snapshot_diff.source_id AND s.tenant_id = public.app_current_tenant())'
);

DROP FUNCTION apply_child_rls(text, text);

-- 10. Least-privilege grants for rag_app.
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM rag_app;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM rag_app;
REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public FROM rag_app;
GRANT USAGE ON SCHEMA public TO rag_app;
-- Read access is tenant-scoped by RLS above.
GRANT SELECT ON ALL TABLES IN SCHEMA public TO rag_app;
-- Business data writes (no DELETE; approval/evidence/identity/audit-anchor writes excluded).
GRANT INSERT, UPDATE ON TABLE
    knowledge_base, kb_access_grant, raw_content_grant, artifact, config_version,
    workflow_run, workflow_step, job_run, job_item, job_stage, idempotency_record,
    dead_letter_record, document, document_kb, document_version, chunk, embedding,
    index_version, index_version_chunk, stored_object, source, source_version,
    source_page, snapshot, snapshot_page, snapshot_diff, config_change,
    source_registry_change, release_candidate, release, verification_waiver,
    quarantine_record TO rag_app;
GRANT INSERT ON TABLE audit_event, audit_verification_run TO rag_app;
GRANT INSERT, UPDATE ON TABLE audit_outbox TO rag_app;
GRANT INSERT, UPDATE ON TABLE reauthentication_proof TO rag_app;
GRANT EXECUTE ON FUNCTION app_current_tenant() TO rag_app;
GRANT EXECUTE ON FUNCTION app_quarantine_tenant(text, text, text) TO rag_app;
GRANT EXECUTE ON FUNCTION validate_evidence_bundle(text, text) TO rag_app;
