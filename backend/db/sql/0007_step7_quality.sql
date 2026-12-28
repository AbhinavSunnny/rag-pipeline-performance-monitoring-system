-- Step 7 quality-review persistence for answer flags and claim reviews.

CREATE TABLE answer_flag (
    flag_id text PRIMARY KEY,
    answer_id text NOT NULL REFERENCES answer(answer_id),
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    actor_id text NOT NULL REFERENCES actor(actor_id),
    reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 1000),
    state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'reviewed', 'dismissed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz
);

CREATE INDEX answer_flag_answer_idx ON answer_flag (answer_id, created_at);
CREATE INDEX answer_flag_tenant_state_idx ON answer_flag (tenant_id, state, created_at);

CREATE TABLE answer_claim_review (
    review_id text PRIMARY KEY,
    claim_id text REFERENCES answer_claim(claim_id),
    answer_id text NOT NULL REFERENCES answer(answer_id),
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    reviewer_id text NOT NULL REFERENCES actor(actor_id),
    verdict text NOT NULL CHECK (verdict IN ('supported', 'unsupported', 'citation_mismatch')),
    note text,
    reviewed_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX answer_claim_review_claim_idx ON answer_claim_review (claim_id, reviewed_at);
CREATE INDEX answer_claim_review_answer_idx ON answer_claim_review (answer_id, reviewed_at);

ALTER TABLE answer_flag ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON answer_flag
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

ALTER TABLE answer_claim_review ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON answer_claim_review
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

CREATE FUNCTION enforce_claim_review_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'answer_claim_review records are append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER answer_claim_review_no_update_delete
BEFORE UPDATE OR DELETE ON answer_claim_review
FOR EACH ROW EXECUTE FUNCTION enforce_claim_review_append_only();

GRANT SELECT, INSERT, UPDATE ON TABLE answer_flag TO rag_app;
GRANT SELECT, INSERT ON TABLE answer_claim_review TO rag_app;
GRANT SELECT ON TABLE answer_flag, answer_claim_review TO rag_approval_writer, rag_eval;

GRANT UPDATE ON TABLE quarantine_record TO rag_app;
