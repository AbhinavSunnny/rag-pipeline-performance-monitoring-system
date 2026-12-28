-- ITER-003 Step 5: retrieval support and grounded answering schema.

CREATE EXTENSION IF NOT EXISTS vector;

-- Lexical search representation for chunks (text is already stored as an
-- object; this table gives PostgreSQL FTS a queryable tsvector + GIN index).
CREATE TABLE chunk_search (
    chunk_id text PRIMARY KEY REFERENCES chunk(chunk_id),
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    doc_version_id text NOT NULL REFERENCES document_version(doc_version_id),
    content text NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED
);
CREATE INDEX chunk_search_tsv_gin ON chunk_search USING gin (tsv);

-- Local test embedding vectors are 16-dimensional (deterministic test
-- provider); production embedding dimensions remain governed by Q-005/Q-011
-- and require a migration when a real provider is selected.
ALTER TABLE embedding ADD COLUMN embedding_vector vector(16);
CREATE INDEX embedding_vector_hnsw
    ON embedding USING hnsw (embedding_vector vector_cosine_ops);

CREATE TABLE question (
    request_id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    actor_id text NOT NULL REFERENCES actor(actor_id),
    question_text text NOT NULL,
    origin text NOT NULL DEFAULT 'user' CHECK (origin IN ('user', 'suggestion')),
    suggestion_id text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE question_kb_scope (
    request_id text NOT NULL REFERENCES question(request_id),
    kb_id text NOT NULL REFERENCES knowledge_base(kb_id),
    PRIMARY KEY (request_id, kb_id)
);

CREATE TABLE retrieval_attempt (
    attempt_id text PRIMARY KEY,
    request_id text NOT NULL REFERENCES question(request_id),
    attempt_no integer NOT NULL CHECK (attempt_no >= 1),
    index_version_id text REFERENCES index_version(index_version_id),
    config_version_id text NOT NULL REFERENCES config_version(config_version_id),
    query_used text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    state text NOT NULL DEFAULT 'completed'
        CHECK (state IN ('completed', 'failed', 'abandoned')),
    termination_reason text,
    UNIQUE (request_id, attempt_no)
);

CREATE TABLE retrieval_evidence (
    evidence_id text PRIMARY KEY,
    attempt_id text NOT NULL REFERENCES retrieval_attempt(attempt_id),
    chunk_id text NOT NULL REFERENCES chunk(chunk_id),
    rank integer NOT NULL CHECK (rank >= 1),
    score double precision NOT NULL,
    used_in_answer boolean NOT NULL DEFAULT false,
    UNIQUE (attempt_id, chunk_id)
);

CREATE TABLE sufficiency_decision (
    decision_id text PRIMARY KEY,
    request_id text NOT NULL REFERENCES question(request_id),
    attempt_id text NOT NULL UNIQUE REFERENCES retrieval_attempt(attempt_id),
    config_version_id text NOT NULL REFERENCES config_version(config_version_id),
    thresholds_snapshot jsonb NOT NULL,
    top_score double precision NOT NULL,
    coverage_score double precision NOT NULL,
    decision text NOT NULL CHECK (decision IN (
        'sufficient', 'insufficient', 'out_of_scope', 'conflict', 'ambiguous'
    )),
    reason_code text,
    conflict_detected boolean NOT NULL DEFAULT false,
    is_final boolean NOT NULL DEFAULT false,
    decided_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX sufficiency_decision_final_uq
    ON sufficiency_decision (request_id) WHERE is_final;

CREATE TABLE answer (
    answer_id text PRIMARY KEY,
    request_id text NOT NULL UNIQUE REFERENCES question(request_id),
    decision_id text NOT NULL REFERENCES sufficiency_decision(decision_id),
    status text NOT NULL CHECK (status IN ('answered', 'abstained')),
    reason_code text,
    answer_text text NOT NULL,
    groundedness_score double precision NOT NULL DEFAULT 0.0,
    conflict_detected boolean NOT NULL DEFAULT false,
    premise_verdict text NOT NULL DEFAULT 'none'
        CHECK (premise_verdict IN ('none', 'corrected', 'refused')),
    injection_flagged boolean NOT NULL DEFAULT false,
    latency_ms integer,
    prompt_tokens integer,
    completion_tokens integer,
    model_version_id text REFERENCES artifact(artifact_id),
    prompt_version_id text REFERENCES artifact(artifact_id),
    raw_prompt_ciphertext bytea,
    raw_response_ciphertext bytea,
    raw_content_nonce bytea,
    raw_content_key_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (status = 'answered' OR reason_code IS NOT NULL)
);

CREATE TABLE answer_claim (
    claim_id text PRIMARY KEY,
    answer_id text NOT NULL REFERENCES answer(answer_id),
    claim_index integer NOT NULL CHECK (claim_index >= 0),
    claim_text text NOT NULL,
    verdict text NOT NULL CHECK (verdict IN ('supported', 'unsupported', 'removed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (answer_id, claim_index)
);

CREATE TABLE citation (
    citation_id text PRIMARY KEY,
    answer_id text NOT NULL REFERENCES answer(answer_id),
    doc_id text NOT NULL REFERENCES document(doc_id),
    doc_version_id text NOT NULL REFERENCES document_version(doc_version_id),
    chunk_id text NOT NULL REFERENCES chunk(chunk_id),
    char_start integer NOT NULL CHECK (char_start >= 0),
    char_end integer NOT NULL CHECK (char_end > char_start),
    snippet text NOT NULL,
    source_id text REFERENCES source(source_id),
    source_version_label text,
    canonical_url text,
    licence_spdx text,
    validation_status text NOT NULL CHECK (validation_status IN (
        'valid', 'unresolved', 'snippet_mismatch'
    )),
    validated_at timestamptz,
    UNIQUE (answer_id, chunk_id, char_start)
);

CREATE TABLE answer_claim_evidence (
    claim_evidence_id text PRIMARY KEY,
    claim_id text NOT NULL REFERENCES answer_claim(claim_id),
    chunk_id text NOT NULL REFERENCES chunk(chunk_id),
    citation_id text REFERENCES citation(citation_id),
    evidence_id text REFERENCES retrieval_evidence(evidence_id),
    support_type text NOT NULL DEFAULT 'direct' CHECK (support_type IN ('direct', 'inferred')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (claim_id, chunk_id)
);

ALTER TABLE chunk_search ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON chunk_search
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

ALTER TABLE question ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON question
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

ALTER TABLE question_kb_scope ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON question_kb_scope
    USING (EXISTS (SELECT 1 FROM question q WHERE q.request_id = question_kb_scope.request_id
                   AND q.tenant_id = public.app_current_tenant()))
    WITH CHECK (EXISTS (SELECT 1 FROM question q WHERE q.request_id = question_kb_scope.request_id
                        AND q.tenant_id = public.app_current_tenant()));

ALTER TABLE retrieval_attempt ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON retrieval_attempt
    USING (EXISTS (SELECT 1 FROM question q WHERE q.request_id = retrieval_attempt.request_id
                   AND q.tenant_id = public.app_current_tenant()))
    WITH CHECK (EXISTS (SELECT 1 FROM question q WHERE q.request_id = retrieval_attempt.request_id
                        AND q.tenant_id = public.app_current_tenant()));

ALTER TABLE retrieval_evidence ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON retrieval_evidence
    USING (EXISTS (
        SELECT 1 FROM retrieval_attempt ra JOIN question q ON q.request_id = ra.request_id
        WHERE ra.attempt_id = retrieval_evidence.attempt_id
          AND q.tenant_id = public.app_current_tenant()
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM retrieval_attempt ra JOIN question q ON q.request_id = ra.request_id
        WHERE ra.attempt_id = retrieval_evidence.attempt_id
          AND q.tenant_id = public.app_current_tenant()
    ));

ALTER TABLE sufficiency_decision ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON sufficiency_decision
    USING (EXISTS (SELECT 1 FROM question q WHERE q.request_id = sufficiency_decision.request_id
                   AND q.tenant_id = public.app_current_tenant()))
    WITH CHECK (EXISTS (SELECT 1 FROM question q WHERE q.request_id = sufficiency_decision.request_id
                        AND q.tenant_id = public.app_current_tenant()));

ALTER TABLE answer ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON answer
    USING (EXISTS (SELECT 1 FROM question q WHERE q.request_id = answer.request_id
                   AND q.tenant_id = public.app_current_tenant()))
    WITH CHECK (EXISTS (SELECT 1 FROM question q WHERE q.request_id = answer.request_id
                        AND q.tenant_id = public.app_current_tenant()));

ALTER TABLE answer_claim ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON answer_claim
    USING (EXISTS (
        SELECT 1 FROM answer a JOIN question q ON q.request_id = a.request_id
        WHERE a.answer_id = answer_claim.answer_id
          AND q.tenant_id = public.app_current_tenant()
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM answer a JOIN question q ON q.request_id = a.request_id
        WHERE a.answer_id = answer_claim.answer_id
          AND q.tenant_id = public.app_current_tenant()
    ));

ALTER TABLE citation ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON citation
    USING (EXISTS (
        SELECT 1 FROM answer a JOIN question q ON q.request_id = a.request_id
        WHERE a.answer_id = citation.answer_id
          AND q.tenant_id = public.app_current_tenant()
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM answer a JOIN question q ON q.request_id = a.request_id
        WHERE a.answer_id = citation.answer_id
          AND q.tenant_id = public.app_current_tenant()
    ));

ALTER TABLE answer_claim_evidence ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON answer_claim_evidence
    USING (EXISTS (
        SELECT 1 FROM answer_claim ac
        JOIN answer a ON a.answer_id = ac.answer_id
        JOIN question q ON q.request_id = a.request_id
        WHERE ac.claim_id = answer_claim_evidence.claim_id
          AND q.tenant_id = public.app_current_tenant()
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM answer_claim ac
        JOIN answer a ON a.answer_id = ac.answer_id
        JOIN question q ON q.request_id = a.request_id
        WHERE ac.claim_id = answer_claim_evidence.claim_id
          AND q.tenant_id = public.app_current_tenant()
    ));

GRANT SELECT, INSERT, UPDATE ON TABLE
    chunk_search, question, question_kb_scope, retrieval_attempt,
    retrieval_evidence, sufficiency_decision, answer, answer_claim,
    answer_claim_evidence, citation
TO rag_app;
