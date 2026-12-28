-- ITER-004 Step 4 incident response, corrective actions, evidence exports and validation extensions.

CREATE TABLE incident (
    incident_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    origin text NOT NULL CHECK (origin IN ('alert_triggered', 'manually_reported', 'system_detected')),
    reported_by_actor_id text REFERENCES actor(actor_id),
    title text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('critical', 'high', 'medium', 'low', 'info')),
    state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'acknowledged', 'investigating', 'mitigated', 'resolved', 'closed')),
    opened_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz,
    owner_actor_id text REFERENCES actor(actor_id),
    affected_request_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
    version_ids jsonb NOT NULL DEFAULT '{}'::jsonb,
    impact_summary text,
    root_cause text,
    disposition text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE incident_alert (
    incident_id text NOT NULL REFERENCES incident(incident_id),
    alert_id text NOT NULL REFERENCES alert(alert_id),
    linked_at timestamptz NOT NULL DEFAULT now(),
    linked_by text REFERENCES actor(actor_id),
    PRIMARY KEY (incident_id, alert_id)
);

CREATE TABLE incident_service (
    incident_id text NOT NULL REFERENCES incident(incident_id),
    service text NOT NULL,
    stage text,
    impact_note text,
    PRIMARY KEY (incident_id, service)
);

CREATE TABLE incident_timeline_event (
    timeline_id text PRIMARY KEY,
    incident_id text NOT NULL REFERENCES incident(incident_id),
    occurred_at timestamptz NOT NULL DEFAULT now(),
    event_type text NOT NULL,
    ref_type text,
    ref_id text,
    summary text NOT NULL,
    recorded_by text REFERENCES actor(actor_id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE incident_annotation (
    annotation_id text PRIMARY KEY,
    incident_id text NOT NULL REFERENCES incident(incident_id),
    note_type text NOT NULL CHECK (note_type IN ('finding', 'root_cause', 'contributing_factor', 'impact')),
    body text NOT NULL,
    author_id text NOT NULL REFERENCES actor(actor_id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE corrective_action (
    action_id text PRIMARY KEY,
    incident_id text NOT NULL REFERENCES incident(incident_id),
    description text NOT NULL,
    owner_actor_id text NOT NULL REFERENCES actor(actor_id),
    due_at timestamptz,
    state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'in_progress', 'done', 'verified', 'dismissed')),
    completed_at timestamptz,
    verification_note text,
    evidence_bundle_id text REFERENCES evidence_bundle(bundle_id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE evidence_export (
    export_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    bundle_id text NOT NULL REFERENCES evidence_bundle(bundle_id),
    exported_by text NOT NULL REFERENCES actor(actor_id),
    exported_at timestamptz NOT NULL DEFAULT now(),
    redaction_policy_version text NOT NULL,
    format text NOT NULL DEFAULT 'json' CHECK (format IN ('json')),
    manifest_digest text NOT NULL,
    item_count integer NOT NULL CHECK (item_count >= 0),
    approval_id text REFERENCES approval_request(approval_id),
    raw_content_included boolean NOT NULL DEFAULT false
);

ALTER TABLE evidence_bundle
    ADD CONSTRAINT evidence_bundle_incident_fk FOREIGN KEY (incident_id) REFERENCES incident(incident_id);

CREATE FUNCTION enforce_incident_origin() RETURNS trigger AS $$
BEGIN
    IF NEW.origin = 'manually_reported' AND NEW.reported_by_actor_id IS NULL THEN
        RAISE EXCEPTION 'manually_reported incident requires reported_by_actor_id';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER incident_origin_check
BEFORE INSERT OR UPDATE ON incident
FOR EACH ROW EXECUTE FUNCTION enforce_incident_origin();

CREATE FUNCTION enforce_incident_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'incident timeline and annotations are append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER incident_timeline_no_update_delete
BEFORE UPDATE OR DELETE ON incident_timeline_event
FOR EACH ROW EXECUTE FUNCTION enforce_incident_append_only();
CREATE TRIGGER incident_annotation_no_update_delete
BEFORE UPDATE OR DELETE ON incident_annotation
FOR EACH ROW EXECUTE FUNCTION enforce_incident_append_only();

CREATE FUNCTION enforce_evidence_bundle_immutable() RETURNS trigger AS $$
BEGIN
    IF OLD.completeness_state = 'validated' THEN
        IF NEW.completeness_state <> 'validated'
           OR NEW.manifest_digest IS DISTINCT FROM OLD.manifest_digest
           OR NEW.incident_id IS DISTINCT FROM OLD.incident_id
           OR NEW.approval_id IS DISTINCT FROM OLD.approval_id
           OR NEW.redaction_policy_version IS DISTINCT FROM OLD.redaction_policy_version
           OR NEW.created_by IS DISTINCT FROM OLD.created_by THEN
            RAISE EXCEPTION 'validated evidence bundle is immutable';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER evidence_bundle_immutable
BEFORE UPDATE ON evidence_bundle
FOR EACH ROW EXECUTE FUNCTION enforce_evidence_bundle_immutable();

CREATE FUNCTION enforce_evidence_item_pending() RETURNS trigger AS $$
DECLARE
    bundle_state text;
BEGIN
    SELECT completeness_state INTO bundle_state FROM evidence_bundle
    WHERE bundle_id = COALESCE(NEW.bundle_id, OLD.bundle_id);
    IF bundle_state IS DISTINCT FROM 'pending' AND bundle_state IS DISTINCT FROM 'incomplete' THEN
        RAISE EXCEPTION 'evidence items can only change while bundle is pending/incomplete';
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER evidence_item_pending_only
BEFORE INSERT OR UPDATE OR DELETE ON evidence_item
FOR EACH ROW EXECUTE FUNCTION enforce_evidence_item_pending();

CREATE FUNCTION enforce_evidence_export() RETURNS trigger AS $$
DECLARE
    bundle evidence_bundle%ROWTYPE;
    req approval_request%ROWTYPE;
BEGIN
    SELECT * INTO bundle FROM evidence_bundle WHERE bundle_id = NEW.bundle_id;
    IF NOT FOUND OR bundle.tenant_id <> NEW.tenant_id THEN
        RAISE EXCEPTION 'evidence export requires a tenant evidence bundle';
    END IF;
    IF bundle.completeness_state <> 'validated' THEN
        RAISE EXCEPTION 'evidence export requires a validated bundle';
    END IF;
    IF NEW.raw_content_included THEN
        IF NEW.approval_id IS NULL THEN
            RAISE EXCEPTION 'raw evidence export requires approval';
        END IF;
        SELECT * INTO req FROM approval_request WHERE approval_id = NEW.approval_id;
        IF NOT FOUND OR req.action_type <> 'raw_content_access' OR req.state <> 'approved' THEN
            RAISE EXCEPTION 'raw evidence export requires approved raw_content_access request';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER evidence_export_guard
BEFORE INSERT ON evidence_export
FOR EACH ROW EXECUTE FUNCTION enforce_evidence_export();

CREATE FUNCTION enforce_evidence_export_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'evidence exports are immutable';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER evidence_export_no_update_delete
BEFORE UPDATE OR DELETE ON evidence_export
FOR EACH ROW EXECUTE FUNCTION enforce_evidence_export_append_only();

ALTER TABLE incident ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON incident USING (tenant_id = public.app_current_tenant()) WITH CHECK (tenant_id = public.app_current_tenant());
ALTER TABLE incident_alert ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON incident_alert USING (EXISTS (SELECT 1 FROM incident i WHERE i.incident_id = incident_alert.incident_id AND i.tenant_id = public.app_current_tenant())) WITH CHECK (EXISTS (SELECT 1 FROM incident i WHERE i.incident_id = incident_alert.incident_id AND i.tenant_id = public.app_current_tenant()));
ALTER TABLE incident_service ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON incident_service USING (EXISTS (SELECT 1 FROM incident i WHERE i.incident_id = incident_service.incident_id AND i.tenant_id = public.app_current_tenant())) WITH CHECK (EXISTS (SELECT 1 FROM incident i WHERE i.incident_id = incident_service.incident_id AND i.tenant_id = public.app_current_tenant()));
ALTER TABLE incident_timeline_event ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON incident_timeline_event USING (EXISTS (SELECT 1 FROM incident i WHERE i.incident_id = incident_timeline_event.incident_id AND i.tenant_id = public.app_current_tenant())) WITH CHECK (EXISTS (SELECT 1 FROM incident i WHERE i.incident_id = incident_timeline_event.incident_id AND i.tenant_id = public.app_current_tenant()));
ALTER TABLE incident_annotation ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON incident_annotation USING (EXISTS (SELECT 1 FROM incident i WHERE i.incident_id = incident_annotation.incident_id AND i.tenant_id = public.app_current_tenant())) WITH CHECK (EXISTS (SELECT 1 FROM incident i WHERE i.incident_id = incident_annotation.incident_id AND i.tenant_id = public.app_current_tenant()));
ALTER TABLE corrective_action ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON corrective_action USING (EXISTS (SELECT 1 FROM incident i WHERE i.incident_id = corrective_action.incident_id AND i.tenant_id = public.app_current_tenant())) WITH CHECK (EXISTS (SELECT 1 FROM incident i WHERE i.incident_id = corrective_action.incident_id AND i.tenant_id = public.app_current_tenant()));
ALTER TABLE evidence_export ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON evidence_export USING (tenant_id = public.app_current_tenant()) WITH CHECK (tenant_id = public.app_current_tenant());

GRANT SELECT, INSERT, UPDATE ON TABLE incident, incident_alert, incident_service, corrective_action TO rag_app;
GRANT SELECT, INSERT ON TABLE incident_timeline_event, incident_annotation TO rag_app;
GRANT SELECT ON TABLE evidence_export TO rag_app;
GRANT SELECT ON TABLE incident, incident_alert, incident_service, incident_timeline_event, incident_annotation, corrective_action, evidence_export TO rag_approval_writer, rag_eval;
GRANT SELECT, INSERT ON TABLE evidence_export TO rag_approval_writer;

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
    manifest_text text := '';
    v_manifest_digest text;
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
        ELSIF item.ref_type = 'alert' THEN
            SELECT EXISTS (SELECT 1 FROM alert WHERE alert_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'incident' THEN
            SELECT EXISTS (SELECT 1 FROM incident WHERE incident_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'incident_timeline_event' THEN
            SELECT EXISTS (SELECT 1 FROM incident_timeline_event WHERE timeline_id = item.ref_id) INTO ref_ok;
        ELSIF item.ref_type = 'evidence_export' THEN
            SELECT EXISTS (SELECT 1 FROM evidence_export WHERE export_id = item.ref_id) INTO ref_ok;
        ELSE
            RAISE EXCEPTION 'unsupported evidence reference type';
        END IF;
        IF NOT ref_ok THEN
            RAISE EXCEPTION 'evidence item reference does not exist';
        END IF;
        manifest_text := manifest_text || item.item_type || '|' || item.ref_type || '|'
            || item.ref_id || '|' || coalesce(item.stored_object_key, '') || '|'
            || coalesce(item.digest, '') || E'\n';
    END LOOP;
    v_manifest_digest := md5(manifest_text);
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
    SET completeness_state = 'validated', validated_at = now(),
        validated_by = p_validated_by, manifest_digest = v_manifest_digest
    WHERE bundle_id = p_bundle_id;
END;
$$;

REVOKE ALL ON FUNCTION validate_evidence_bundle(text, text) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION validate_evidence_bundle(text, text) FROM rag_app;
GRANT EXECUTE ON FUNCTION validate_evidence_bundle(text, text) TO rag_approval_writer;

-- 8. Strengthened AM-01 and application guards.

