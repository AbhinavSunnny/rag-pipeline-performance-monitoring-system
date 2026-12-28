"""Step 6 CI/manifest slice checks."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_sbom_generator_produces_cyclonedx_json() -> None:
    output = ROOT / ".pytest_step6_sbom.json"
    try:
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "generate_sbom.py"), "--output", str(output)],
            check=True,
            capture_output=True,
            text=True,
        )
        payload = json.loads(output.read_text())
        assert payload["bomFormat"] == "CycloneDX"
        assert payload["specVersion"] == "1.5"
        assert payload["components"]
        assert all("purl" in component for component in payload["components"])
    finally:
        output.unlink(missing_ok=True)


def test_ci_workflow_has_quality_integration_security_and_sbom() -> None:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    assert set(workflow["jobs"]) >= {"quality", "integration", "security-and-sbom"}
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "scripts/run_checks.sh --integration" in text
    assert "generate_sbom.py" in text
    assert "Secret scan" in text
    assert "pgvector/pgvector:pg17" in text


def test_k8s_reference_manifests_are_secret_free_and_hardened() -> None:
    for name in ("api.yaml", "worker.yaml", "frontend.yaml"):
        documents = list(
            yaml.safe_load_all((ROOT / "deployment" / "k8s" / "base" / name).read_text())
        )
        deployments = [doc for doc in documents if doc and doc.get("kind") == "Deployment"]
        assert len(deployments) == 1
        pod_spec = deployments[0]["spec"]["template"]["spec"]
        assert pod_spec["securityContext"]["runAsNonRoot"] is True
        container = pod_spec["containers"][0]
        assert container["securityContext"]["allowPrivilegeEscalation"] is False
        assert container["securityContext"]["readOnlyRootFilesystem"] is True
        assert "ALL" in container["securityContext"]["capabilities"]["drop"]
        assert "envFrom" in container and "env" not in container
        assert "secretRef" in container["envFrom"][0]
        assert not any(doc.get("kind") == "Secret" for doc in documents if doc)
        assert "stringData" not in str(documents)


def test_k6_scenarios_authored_and_shell_script_parses() -> None:
    load_dir = ROOT / "tests" / "load" / "k6"
    for name in ("steady", "ramp", "spike", "soak"):
        text = (load_dir / f"{name}.js").read_text()
        assert "buildOptions" in text
        assert "healthCheck" in text
    lib = (load_dir / "lib.js").read_text()
    assert "RAG_K6_P95_MS" in lib
    subprocess.run(["bash", "-n", str(ROOT / "scripts" / "backup_restore_drill.sh")], check=True)
    script = (ROOT / "scripts" / "backup_restore_drill.sh").read_text()
    assert "ALLOW_RESTORE_DRILL" in script
    assert "pg_dump" in script and "pg_restore" in script and "dropdb" in script
