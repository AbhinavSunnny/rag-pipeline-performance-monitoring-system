"""Local development configuration for the Step 1 foundation."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated environment configuration.

    Values are local-development defaults only. No production credentials or
    provider secrets belong in this file; override with environment variables
    prefixed with ``RAG_`` or an untracked ``configs/local.env``.
    """

    model_config = SettingsConfigDict(
        env_prefix="RAG_",
        env_file="configs/local.env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["local", "staging", "production"] = "local"
    service_name: str = "rag-platform"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://rag_dev:rag_dev_local_only@127.0.0.1:5433/rag_dev"
    valkey_url: str = "redis://127.0.0.1:6380/0"
    object_store_path: Path = Path("data/objects")

    # Step 3 API identity/security configuration. Local development defaults
    # are non-secret; secrets are supplied through environment or a protected
    # file and never stored in this repository. Q-016 policy values have no
    # defaults and must be configured explicitly.
    oidc_issuer: str = "http://127.0.0.1:8765/dev-issuer"
    oidc_audience: str = "rag-platform-api"
    oidc_key_id: str = "dev-key-1"
    oidc_public_key_file: Path | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    oidc_authorization_endpoint: str | None = None
    oidc_token_endpoint: str | None = None
    oidc_jwks_uri: str | None = None
    oidc_tenant_claim: str = "tenant_id"
    oidc_redirect_uri: str = "http://127.0.0.1:8501/?oidc_callback=1"
    reauth_hmac_secret: SecretStr | None = None
    reauth_hmac_secret_file: Path | None = None
    reauth_policy_ttl_seconds: int | None = None
    session_idle_timeout_seconds: int | None = None
    session_warning_before_seconds: int | None = None
    max_request_body_bytes: int = 1_000_000
    rate_limit_per_minute: int | None = None
    ingestion_eager: bool = False
    # TD-14 tokenizer selection: None keeps the deterministic whitespace word
    # count that matches the local test provider; set a tiktoken encoding name
    # (for example cl100k_base) only when the configured model tokenizer matches.
    tokenizer_encoding: str | None = None
    raw_content_encryption_key: SecretStr | None = None
    raw_content_encryption_key_file: Path | None = None
    source_fixture_root: Path = Path("data/source_fixtures")

    # ITER-004 Step 1 telemetry configuration. Local profile defaults to
    # in-memory exporters; staging/production select otlp via environment.
    # No retention values, SLO thresholds or provider choices are invented.
    otel_enabled: bool = True
    otel_service_name: str = "rag-platform-api"
    otel_service_version: str = "0.1.0"
    otel_traces_exporter: Literal["memory", "console", "otlp", "none"] = "memory"
    otel_metrics_exporter: Literal["memory", "console", "otlp", "none"] = "memory"
    otel_logs_exporter: Literal["memory", "console", "otlp", "none"] = "memory"
    otel_exporter_otlp_endpoint: str = "http://127.0.0.1:4318"
    otel_success_sample_ratio: float = 1.0
    otel_max_queue_size: int = 2048
    otel_max_log_queue_size: int = 1024
    otel_schedule_delay_ms: int = 5000
    otel_export_timeout_ms: int = 5000
    telemetry_gap_expected_interval_seconds: int = 60

    # ITER-004 Step 3 detection/alerting configuration; no thresholds or SLO values.
    alert_evaluation_interval_seconds: int = 60
    victoria_metrics_url: str | None = None


@lru_cache
def get_settings() -> Settings:
    """Return cached settings for the current process."""

    return Settings()
