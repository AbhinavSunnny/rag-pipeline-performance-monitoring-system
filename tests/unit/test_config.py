from rag.config import Settings


def test_local_defaults() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.app_env == "local"
    assert settings.service_name == "rag-platform"
    assert settings.log_level == "INFO"
    assert settings.database_url.endswith("/rag_dev")
    assert settings.valkey_url.endswith(":6380/0")
    assert str(settings.object_store_path) == "data/objects"


def test_environment_override(monkeypatch) -> None:
    monkeypatch.setenv("RAG_APP_ENV", "staging")
    monkeypatch.setenv("RAG_DATABASE_URL", "postgresql+psycopg://user:pw@db:5432/rag")
    monkeypatch.setenv("RAG_OBJECT_STORE_PATH", "/tmp/objects")

    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.app_env == "staging"
    assert settings.database_url == "postgresql+psycopg://user:pw@db:5432/rag"
    assert str(settings.object_store_path) == "/tmp/objects"
