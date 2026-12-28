-- ITER-004 Step 5 release candidate pinning, deployment events and rollback records.

CREATE TABLE release_candidate_artifact (
    release_candidate_id text NOT NULL REFERENCES release_candidate(release_candidate_id),
    artifact_id text NOT NULL REFERENCES artifact(artifact_id),
    role text NOT NULL CHECK (role IN (
        'code_image', 'model', 'prompt', 'embedding_model', 'reranker',
        'index', 'config', 'evaluation_set', 'monitoring_config'
    )),
    PRIMARY KEY (release_candidate_id, artifact_id, role)
);

CREATE UNIQUE INDEX release_candidate_required_roles_uq
    ON release_candidate_artifact (release_candidate_id, role)
    WHERE role IN ('code_image', 'model', 'prompt', 'embedding_model', 'index');

CREATE TABLE deployment_event (
    event_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    release_id text NOT NULL REFERENCES release(release_id),
    environment text NOT NULL CHECK (environment IN ('development', 'staging', 'production')),
    event_type text NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('pass', 'fail', 'info')),
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    recorded_by text REFERENCES actor(actor_id)
);

CREATE TABLE rollback_record (
    rollback_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    release_id text NOT NULL REFERENCES release(release_id),
    target_release_id text NOT NULL REFERENCES release(release_id),
    approval_id text NOT NULL REFERENCES approval_request(approval_id),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN (
        'pending', 'executing', 'verifying', 'verified', 'failed'
    )),
    started_at timestamptz,
    verification_started_at timestamptz,
    completed_at timestamptz,
    measured_duration interval,
    verification_result text CHECK (verification_result IN ('pass', 'fail')),
    verified_against_baseline_id text REFERENCES baseline_record(baseline_id),
    verification_evidence_bundle_id text REFERENCES evidence_bundle(bundle_id),
    failure_incident_id text REFERENCES incident(incident_id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE FUNCTION enforce_rollback_target_known_good() RETURNS trigger AS $$
DECLARE
    target release%ROWTYPE;
    source release%ROWTYPE;
BEGIN
    SELECT * INTO source FROM release WHERE release_id = NEW.release_id;
    SELECT * INTO target FROM release WHERE release_id = NEW.target_release_id;
    IF source IS NULL OR target IS NULL THEN
        RAISE EXCEPTION 'rollback requires existing release and target';
    END IF;
    IF source.tenant_id <> NEW.tenant_id OR target.tenant_id <> NEW.tenant_id THEN
        RAISE EXCEPTION 'rollback tenant mismatch';
    END IF;
    IF NOT target.is_known_good THEN
        RAISE EXCEPTION 'rollback target must be a known-good release';
    END IF;
    IF target.environment <> source.environment THEN
        RAISE EXCEPTION 'rollback target environment must match release environment';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER rollback_target_known_good
BEFORE INSERT ON rollback_record
FOR EACH ROW EXECUTE FUNCTION enforce_rollback_target_known_good();

CREATE FUNCTION enforce_rollback_outcome() RETURNS trigger AS $$
BEGIN
    IF NEW.state = 'verified' AND NEW.verification_result IS DISTINCT FROM 'pass' THEN
        RAISE EXCEPTION 'verified rollback requires verification_result=pass';
    END IF;
    IF NEW.state = 'failed' AND NEW.failure_incident_id IS NULL THEN
        RAISE EXCEPTION 'failed rollback requires failure_incident_id';
    END IF;
    IF NEW.state = 'verified' AND NEW.completed_at IS NULL THEN
        RAISE EXCEPTION 'verified rollback requires completed_at';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER rollback_outcome_guard
BEFORE INSERT OR UPDATE ON rollback_record
FOR EACH ROW EXECUTE FUNCTION enforce_rollback_outcome();

CREATE FUNCTION enforce_deployment_event_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'deployment events are append-only';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER deployment_event_no_update_delete
BEFORE UPDATE OR DELETE ON deployment_event
FOR EACH ROW EXECUTE FUNCTION enforce_deployment_event_append_only();

ALTER TABLE release_candidate_artifact ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON release_candidate_artifact
    USING (EXISTS (SELECT 1 FROM release_candidate rc WHERE rc.release_candidate_id = release_candidate_artifact.release_candidate_id AND rc.tenant_id = public.app_current_tenant()))
    WITH CHECK (EXISTS (SELECT 1 FROM release_candidate rc WHERE rc.release_candidate_id = release_candidate_artifact.release_candidate_id AND rc.tenant_id = public.app_current_tenant()));
ALTER TABLE deployment_event ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON deployment_event
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());
ALTER TABLE rollback_record ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON rollback_record
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

GRANT SELECT, INSERT ON TABLE release_candidate_artifact, deployment_event TO rag_app;
GRANT SELECT, INSERT, UPDATE ON TABLE rollback_record TO rag_app;
GRANT SELECT ON TABLE release_candidate_artifact, deployment_event, rollback_record TO rag_approval_writer, rag_eval;
GRANT INSERT, UPDATE ON TABLE verification_waiver TO rag_approval_writer;
