-- ITER-005 Step 2: persistent OIDC login state and server-side API sessions.
-- Additive only; existing bearer authentication, RLS and least-privilege roles remain.

CREATE TABLE oidc_login_transaction (
    state_hash text PRIMARY KEY,
    binding_hash text NOT NULL,
    nonce text NOT NULL,
    code_verifier text NOT NULL,
    redirect_uri text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    CHECK (expires_at > created_at)
);
CREATE INDEX oidc_login_transaction_expires_idx ON oidc_login_transaction (expires_at);

CREATE TABLE api_session (
    session_id text PRIMARY KEY,
    token_hash text NOT NULL UNIQUE,
    csrf_token_hash text NOT NULL,
    issuer text NOT NULL,
    subject text NOT NULL,
    actor_id text NOT NULL REFERENCES actor(actor_id),
    tenant_id text NOT NULL REFERENCES tenant(tenant_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    revoked_reason text,
    CHECK (expires_at > created_at),
    CHECK (length(token_hash) = 64),
    CHECK (length(csrf_token_hash) = 64)
);
CREATE INDEX api_session_tenant_actor_idx ON api_session (tenant_id, actor_id);
CREATE INDEX api_session_expires_idx ON api_session (expires_at);

ALTER TABLE api_session ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON api_session
    USING (tenant_id = public.app_current_tenant())
    WITH CHECK (tenant_id = public.app_current_tenant());

REVOKE ALL PRIVILEGES ON TABLE oidc_login_transaction, api_session FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE oidc_login_transaction, api_session FROM rag_app;
GRANT SELECT, INSERT, UPDATE ON TABLE api_session TO rag_app;

-- Pre-authentication state is accessed only through the hashed-state functions
-- below; rag_app has no direct table privileges on oidc_login_transaction.
CREATE OR REPLACE FUNCTION app_create_oidc_login_transaction(
    p_state_hash text,
    p_binding_hash text,
    p_nonce text,
    p_code_verifier text,
    p_redirect_uri text,
    p_expires_at timestamptz
) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    INSERT INTO oidc_login_transaction (
        state_hash, binding_hash, nonce, code_verifier, redirect_uri, expires_at
    ) VALUES (
        p_state_hash, p_binding_hash, p_nonce, p_code_verifier, p_redirect_uri, p_expires_at
    );
$$;

CREATE OR REPLACE FUNCTION app_consume_oidc_login_transaction(
    p_state_hash text,
    p_binding_hash text
) RETURNS TABLE (
    state_hash text,
    nonce text,
    code_verifier text,
    redirect_uri text,
    expires_at timestamptz
)
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE oidc_login_transaction AS t
    SET consumed_at = now()
    WHERE t.state_hash = p_state_hash
      AND t.binding_hash = p_binding_hash
      AND t.consumed_at IS NULL
      AND t.expires_at > now()
    RETURNING t.state_hash, t.nonce, t.code_verifier, t.redirect_uri, t.expires_at;
$$;

CREATE OR REPLACE FUNCTION app_resolve_api_session(p_token_hash text)
RETURNS TABLE (
    session_id text,
    token_hash text,
    csrf_token_hash text,
    issuer text,
    subject text,
    actor_id text,
    tenant_id text,
    created_at timestamptz,
    last_seen_at timestamptz,
    expires_at timestamptz,
    revoked_at timestamptz,
    revoked_reason text
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT s.session_id, s.token_hash, s.csrf_token_hash, s.issuer, s.subject,
           s.actor_id, s.tenant_id, s.created_at, s.last_seen_at, s.expires_at,
           s.revoked_at, s.revoked_reason
    FROM api_session AS s
    WHERE s.token_hash = p_token_hash;
$$;

REVOKE ALL ON FUNCTION app_create_oidc_login_transaction(
    text, text, text, text, text, timestamptz
) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_consume_oidc_login_transaction(text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_resolve_api_session(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_create_oidc_login_transaction(
    text, text, text, text, text, timestamptz
) TO rag_app;
GRANT EXECUTE ON FUNCTION app_consume_oidc_login_transaction(text, text) TO rag_app;
GRANT EXECUTE ON FUNCTION app_resolve_api_session(text) TO rag_app;
