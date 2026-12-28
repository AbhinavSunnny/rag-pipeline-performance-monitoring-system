import json
from pathlib import Path

from backend.api.app import create_app
from rag.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def test_openapi_draft_has_implemented_step3_paths_and_bearer_security() -> None:
    schema = create_app(Settings()).openapi()
    assert schema["openapi"].startswith("3.1")
    paths = set(schema["paths"])
    assert {
        "/health",
        "/ready",
        "/api/v1/me",
        "/api/v1/session/reauthenticate",
        "/api/v1/approvals/{approval_id}/decisions",
        "/api/v1/evidence-bundles/{bundle_id}/validate",
    } <= paths
    security_schemes = schema.get("components", {}).get("securitySchemes", {})
    assert any(
        scheme.get("type") == "http" and scheme.get("scheme") == "bearer"
        for scheme in security_schemes.values()
    )
    me_operation = schema["paths"]["/api/v1/me"]["get"]
    assert me_operation.get("responses", {}).get("200") is not None

    artifact = json.loads((ROOT / "docs" / "api" / "openapi-3.1-draft.json").read_text())
    assert artifact["openapi"].startswith("3.1")
    assert set(artifact["paths"]) == paths
    assert "test-reauth-hmac-secret" not in json.dumps(artifact)
    assert "secret" not in json.dumps(schema).lower()
