"""Step 2 Kubernetes/Helm production-reference lint artifact checks."""

from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CHART = ROOT / "deployment" / "k8s" / "helm" / "rag-platform"


def test_helm_chart_is_secret_free_and_hardened() -> None:
    chart = yaml.safe_load((CHART / "Chart.yaml").read_text())
    assert chart["apiVersion"] == "v2"
    assert chart["name"] == "rag-platform"
    values = yaml.safe_load((CHART / "values.yaml").read_text())
    assert values["secretRefName"] == "rag-api-secrets"
    assert values["secretRefOptional"] is True
    assert values["api"]["image"] and values["worker"]["image"] and values["frontend"]["image"]
    for template_name in ("api.yaml", "worker.yaml", "frontend.yaml"):
        text = (CHART / "templates" / template_name).read_text()
        assert "secretRef" in text
        assert "stringData" not in text and "kind: Secret" not in text
        assert "podSecurityContext" in text
        assert "containerSecurityContext" in text
    helpers = (CHART / "templates" / "_helpers.tpl").read_text()
    assert "runAsNonRoot: true" in helpers
    assert "allowPrivilegeEscalation: false" in helpers
    assert "readOnlyRootFilesystem: true" in helpers
    assert 'drop: ["ALL"]' in helpers
    assert "PRIVATE KEY" not in str(values)


def test_server_side_lint_script_is_guarded_and_cleans_up() -> None:
    script = ROOT / "scripts" / "k8s_server_lint.sh"
    subprocess.run(["bash", "-n", str(script)], check=True)
    text = script.read_text()
    assert "kind create cluster" in text
    assert "trap cleanup EXIT" in text
    assert "kind delete cluster" in text
    assert "kubectl apply --dry-run=server --validate=strict -k deployment/k8s/base" in text
    assert "helm lint deployment/k8s/helm/rag-platform" in text
    assert "helm template rag-platform deployment/k8s/helm/rag-platform" in text
    assert "kubectl apply --dry-run=server --validate=strict -f -" in text
