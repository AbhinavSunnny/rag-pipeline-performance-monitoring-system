-- ITER-003 Step 6: isolated evaluation database (rag_eval) schema.
-- This database has no cross-database foreign keys to production tables;
-- production roles have no CONNECT privilege (revoked in migration 0006).

REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO rag_eval;

CREATE OR REPLACE FUNCTION public.app_current_tenant() RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT NULLIF(current_setting('app.tenant_id', true), '')
$$;
GRANT EXECUTE ON FUNCTION public.app_current_tenant() TO rag_eval;

CREATE SCHEMA evaluation;
REVOKE ALL ON SCHEMA evaluation FROM PUBLIC;

CREATE TABLE evaluation.evaluation_dataset (
    dataset_id text PRIMARY KEY,
    tenant_id text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('golden', 'benchmark', 'fixture')),
    name text NOT NULL,
    version text NOT NULL,
    digest text NOT NULL,
    data_classification text NOT NULL DEFAULT 'evaluation'
        CHECK (data_classification = 'evaluation'),
    payload_object_key text,
    created_by text,
    approved_by text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, name, version)
);

CREATE TABLE evaluation.eval_case (
    case_id text PRIMARY KEY,
    dataset_id text NOT NULL REFERENCES evaluation.evaluation_dataset(dataset_id),
    question text NOT NULL,
    expected_outcome text NOT NULL,
    expected_answer text,
    expected_reason_code text,
    expected_key_passages jsonb NOT NULL DEFAULT '[]'::jsonb,
    tags jsonb NOT NULL DEFAULT '[]'::jsonb,
    UNIQUE (dataset_id, case_id)
);

CREATE TABLE evaluation.evaluation_run (
    eval_run_id text PRIMARY KEY,
    tenant_id text NOT NULL,
    dataset_id text NOT NULL REFERENCES evaluation.evaluation_dataset(dataset_id),
    data_classification text NOT NULL DEFAULT 'evaluation'
        CHECK (data_classification = 'evaluation'),
    job_id text,
    index_version_id text NOT NULL,
    index_access_mode text NOT NULL CHECK (index_access_mode IN (
        'read_only_production_index', 'evaluation_index'
    )),
    index_manifest_digest_snapshot text NOT NULL,
    config_version_ids jsonb NOT NULL DEFAULT '{}'::jsonb,
    model_version_id text,
    prompt_version_id text,
    mode text NOT NULL CHECK (mode IN ('retrieval-only', 'answer', 'end-to-end')),
    status text NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    scores jsonb NOT NULL DEFAULT '{}'::jsonb,
    gate_result text NOT NULL DEFAULT 'none' CHECK (gate_result IN ('none', 'pass', 'fail')),
    UNIQUE (eval_run_id, dataset_id)
);

CREATE TABLE evaluation.evaluation_report (
    report_id text PRIMARY KEY,
    evaluation_run_id text NOT NULL REFERENCES evaluation.evaluation_run(eval_run_id),
    report_object_key text,
    report_digest text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE evaluation.eval_case_result (
    result_id text PRIMARY KEY,
    eval_run_id text NOT NULL,
    dataset_id text NOT NULL,
    case_id text NOT NULL,
    outcome text NOT NULL,
    answered boolean NOT NULL,
    citation_valid boolean NOT NULL,
    groundedness double precision NOT NULL DEFAULT 0.0,
    reviewer_verdict text,
    notes text,
    FOREIGN KEY (eval_run_id, dataset_id)
        REFERENCES evaluation.evaluation_run(eval_run_id, dataset_id),
    FOREIGN KEY (dataset_id, case_id)
        REFERENCES evaluation.eval_case(dataset_id, case_id)
);

ALTER TABLE evaluation.evaluation_dataset ENABLE ROW LEVEL SECURITY;
ALTER TABLE evaluation.eval_case ENABLE ROW LEVEL SECURITY;
ALTER TABLE evaluation.evaluation_run ENABLE ROW LEVEL SECURITY;
ALTER TABLE evaluation.evaluation_report ENABLE ROW LEVEL SECURITY;
ALTER TABLE evaluation.eval_case_result ENABLE ROW LEVEL SECURITY;

CREATE POLICY eval_tenant_isolation ON evaluation.evaluation_dataset
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());
CREATE POLICY eval_tenant_isolation ON evaluation.evaluation_run
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());
CREATE POLICY eval_tenant_isolation ON evaluation.eval_case
    USING (EXISTS (
        SELECT 1 FROM evaluation.evaluation_dataset d
        WHERE d.dataset_id = eval_case.dataset_id
          AND d.tenant_id = public.app_current_tenant()
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM evaluation.evaluation_dataset d
        WHERE d.dataset_id = eval_case.dataset_id
          AND d.tenant_id = public.app_current_tenant()
    ));
CREATE POLICY eval_tenant_isolation ON evaluation.evaluation_report
    USING (EXISTS (
        SELECT 1 FROM evaluation.evaluation_run r
        WHERE r.eval_run_id = evaluation_report.evaluation_run_id
          AND r.tenant_id = public.app_current_tenant()
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM evaluation.evaluation_run r
        WHERE r.eval_run_id = evaluation_report.evaluation_run_id
          AND r.tenant_id = public.app_current_tenant()
    ));
CREATE POLICY eval_tenant_isolation ON evaluation.eval_case_result
    USING (EXISTS (
        SELECT 1 FROM evaluation.evaluation_run r
        WHERE r.eval_run_id = eval_case_result.eval_run_id
          AND r.tenant_id = public.app_current_tenant()
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM evaluation.evaluation_run r
        WHERE r.eval_run_id = eval_case_result.eval_run_id
          AND r.tenant_id = public.app_current_tenant()
    ));

REVOKE ALL ON ALL TABLES IN SCHEMA evaluation FROM PUBLIC;
GRANT USAGE ON SCHEMA evaluation TO rag_eval;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA evaluation TO rag_eval;
