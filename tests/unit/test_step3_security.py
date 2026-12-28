from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives import serialization
from pydantic import SecretStr

from backend.api.auth import DevOidcIssuer, JwtError, JwtValidator
from backend.api.errors import ApiError
from backend.api.limits import RateLimiter
from backend.api.pagination import decode_cursor, encode_cursor
from backend.api.secret import (
    ReauthSecretConfigError,
    load_reauth_service,
    resolve_reauth_ttl,
)
from rag.config import Settings

ISSUER = "http://dev-issuer.test"
AUDIENCE = "rag-platform-api"


def _issuer_validation():
    issuer = DevOidcIssuer(issuer=ISSUER, audience=AUDIENCE)
    validator = JwtValidator(keys={issuer.kid: issuer.public_key}, issuer=ISSUER, audience=AUDIENCE)
    return issuer, validator


def test_jwt_validates_access_and_step_up_purpose_binding() -> None:
    issuer, validator = _issuer_validation()
    access = issuer.issue_access_token(
        actor_id="actor_1", tenant_id="tenant_1", session_id="session_1", ttl_seconds=300
    )
    claims = validator.validate(access, expected_token_use="access")
    assert claims.actor_id == "actor_1"
    assert claims.tenant_id == "tenant_1"
    assert claims.session_id == "session_1"

    step_up = issuer.issue_step_up_assertion(
        actor_id="actor_1",
        tenant_id="tenant_1",
        session_id="session_1",
        purpose="approval:apr_1:config_change:config_change:change_1",
        ttl_seconds=120,
    )
    step_claims = validator.validate(step_up, expected_token_use="step_up")
    assert step_claims.purpose == "approval:apr_1:config_change:config_change:change_1"
    with pytest.raises(JwtError, match="token use"):
        validator.validate(step_up, expected_token_use="access")
    with pytest.raises(JwtError, match="token use"):
        validator.validate(access, expected_token_use="step_up")


def test_jwt_rejects_expired_wrong_key_issuer_audience_and_malformed_tokens() -> None:
    issuer, validator = _issuer_validation()
    expired = issuer.issue_access_token(
        actor_id="actor_1",
        tenant_id="tenant_1",
        session_id="session_1",
        ttl_seconds=60,
        issued_at=datetime.now(UTC) - timedelta(minutes=10),
    )
    with pytest.raises(JwtError, match="expired"):
        validator.validate(expired)

    wrong_key_issuer = DevOidcIssuer(issuer=ISSUER, audience=AUDIENCE, kid=issuer.kid)
    wrong_key_token = wrong_key_issuer.issue_access_token(
        actor_id="actor_1", tenant_id="tenant_1", session_id="session_1", ttl_seconds=300
    )
    with pytest.raises(JwtError, match="signature"):
        validator.validate(wrong_key_token)

    other_audience_issuer = DevOidcIssuer(issuer=ISSUER, audience="other-aud", kid=issuer.kid)
    wrong_audience = other_audience_issuer.issue_access_token(
        actor_id="actor_1", tenant_id="tenant_1", session_id="session_1", ttl_seconds=300
    )
    with pytest.raises(JwtError, match="issuer or audience|signature"):
        validator.validate(wrong_audience)

    other_issuer = DevOidcIssuer(issuer="http://other", audience=AUDIENCE, kid=issuer.kid)
    wrong_issuer = other_issuer.issue_access_token(
        actor_id="actor_1", tenant_id="tenant_1", session_id="session_1", ttl_seconds=300
    )
    with pytest.raises(JwtError):
        validator.validate(wrong_issuer)

    for malformed in ("", "not-a-jwt", "a.b", "a.b.c"):
        with pytest.raises(JwtError):
            validator.validate(malformed)


def test_jwt_validator_loads_public_key_file(tmp_path) -> None:
    issuer, _ = _issuer_validation()
    public_pem = issuer.public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    key_file = tmp_path / "issuer-public.pem"
    key_file.write_bytes(public_pem)
    validator = JwtValidator.from_public_key_file(
        key_file, kid=issuer.kid, issuer=ISSUER, audience=AUDIENCE
    )
    token = issuer.issue_access_token(
        actor_id="actor_1", tenant_id="tenant_1", session_id="session_1", ttl_seconds=300
    )
    assert validator.validate(token).actor_id == "actor_1"


def test_reauth_secret_provisioning_fails_closed_and_never_leaks_secret(tmp_path) -> None:
    secret = "s" * 40
    with pytest.raises(ReauthSecretConfigError, match="not configured"):
        load_reauth_service(Settings(_env_file=None))

    with pytest.raises(ReauthSecretConfigError, match="at least 32 bytes"):
        load_reauth_service(Settings(_env_file=None, reauth_hmac_secret=SecretStr("short")))

    service = load_reauth_service(Settings(_env_file=None, reauth_hmac_secret=SecretStr(secret)))
    assert service is not None

    secret_file = tmp_path / "reauth.secret"
    secret_file.write_text(secret + "\n")
    secret_file.chmod(0o600)
    assert (
        load_reauth_service(Settings(_env_file=None, reauth_hmac_secret_file=secret_file))
        is not None
    )

    insecure_file = tmp_path / "reauth-insecure.secret"
    insecure_file.write_text(secret)
    insecure_file.chmod(0o644)
    with pytest.raises(ReauthSecretConfigError, match="group or other"):
        load_reauth_service(Settings(_env_file=None, reauth_hmac_secret_file=insecure_file))

    with pytest.raises(ReauthSecretConfigError, match="not both"):
        load_reauth_service(
            Settings(
                _env_file=None,
                reauth_hmac_secret=SecretStr(secret),
                reauth_hmac_secret_file=secret_file,
            )
        )

    with pytest.raises(ReauthSecretConfigError, match="Q-016"):
        resolve_reauth_ttl(Settings(_env_file=None))
    with pytest.raises(ReauthSecretConfigError, match="Q-016"):
        resolve_reauth_ttl(Settings(_env_file=None, reauth_policy_ttl_seconds=0))
    assert resolve_reauth_ttl(Settings(_env_file=None, reauth_policy_ttl_seconds=300)) == 300


def test_pagination_and_rate_limit_hooks() -> None:
    cursor = encode_cursor(50)
    assert decode_cursor(cursor) == 50
    assert decode_cursor(None) == 0
    with pytest.raises(ApiError) as exc_info:
        decode_cursor("not-base64")
    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "validation_error"

    limiter = RateLimiter(None)
    assert limiter.check("actor") == (True, 0)
    limited = RateLimiter(2)
    assert limited.check("actor")[0] is True
    assert limited.check("actor")[0] is True
    allowed, retry = limited.check("actor")
    assert allowed is False
    assert retry >= 1
