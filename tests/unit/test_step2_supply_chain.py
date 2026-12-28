"""Step 2 supply-chain, licence, SBOM, CI and SOPS-template checks."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SUPPLY_CHAIN_SCRIPT = ROOT / "scripts" / "check_supply_chain.py"
SBOM_SCRIPT = ROOT / "scripts" / "generate_sbom.py"


def _load_supply_chain_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_supply_chain", SUPPLY_CHAIN_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args], cwd=ROOT, capture_output=True, text=True, check=False
    )


def test_requirements_lock_pins_approved_parser_libraries_and_rejects_bad_lines(
    tmp_path: Path,
) -> None:
    module = _load_supply_chain_module()
    entries = module.parse_requirements(ROOT / "requirements.lock")
    locked = {name.lower(): version for name, version in entries}
    for package in (
        "pypdf",
        "python-docx",
        "trafilatura",
        "lxml",
        "markdown-it-py",
        "tiktoken",
    ):
        assert package in locked and locked[package]
    bad = tmp_path / "bad.lock"
    bad.write_text("pypdf>=7\n")
    with pytest.raises(module.SupplyChainError):
        module.parse_requirements(bad)
    bad.write_text("pypdf==7.4.2\npypdf==7.4.2\n")
    with pytest.raises(module.SupplyChainError):
        module.parse_requirements(bad)


def test_lock_based_sbom_is_deterministic_complete_and_validated(tmp_path: Path) -> None:
    module = _load_supply_chain_module()
    entries = module.parse_requirements(ROOT / "requirements.lock")
    first = tmp_path / "sbom-1.json"
    second = tmp_path / "sbom-2.json"
    for output in (first, second):
        result = _run_script(
            str(SBOM_SCRIPT),
            "--requirements",
            str(ROOT / "requirements.lock"),
            "--output",
            str(output),
        )
        assert result.returncode == 0, result.stderr
    assert first.read_text() == second.read_text()
    payload = json.loads(first.read_text())
    assert payload["bomFormat"] == "CycloneDX"
    assert payload["specVersion"] == "1.5"
    assert len(payload["components"]) == len(entries)
    assert all("pkg:pypi/" in component["purl"] for component in payload["components"])
    assert module.validate_sbom(first, entries) == []
    tampered = json.loads(first.read_text())
    tampered["components"] = tampered["components"][1:]
    tampered_path = tmp_path / "sbom-tampered.json"
    tampered_path.write_text(json.dumps(tampered))
    errors = module.validate_sbom(tampered_path, entries)
    assert errors and "missing from SBOM" in errors[0]


def test_licence_classification_and_review_list_from_installed_metadata() -> None:
    module = _load_supply_chain_module()
    assert module.classify_licence("MIT") == "allowed"
    assert module.classify_licence("BSD-3-Clause") == "allowed"
    assert module.classify_licence("Apache-2.0 OR BSD-2-Clause") == "allowed"
    assert module.classify_licence("PSF-2.0") == "allowed"
    assert module.classify_licence("LGPL-3.0-only") == "review"
    assert module.classify_licence("Mozilla Public License 2.0 (MPL 2.0)") == "review"
    assert module.classify_licence("UNKNOWN") == "review"
    assert module.classify_licence("AGPL-3.0-only") == "denied"
    assert module.classify_licence("GPL-3.0-or-later") == "denied"
    assert module.classify_licence("SSPL-1.0") == "denied"

    entries = module.parse_requirements(ROOT / "requirements.lock")
    inventory = module.licence_inventory(entries)
    assert len(inventory) == len(entries)
    statuses = {item["name"]: item for item in inventory}
    assert statuses["psycopg"]["status"] == "review"
    assert "LGPL" in statuses["psycopg"]["declared"]
    assert statuses["certifi"]["status"] == "review"
    assert statuses["pypdf"]["status"] == "allowed"
    assert not [item for item in inventory if item["status"] == "denied"]


def test_supply_chain_cli_validates_sbom_licences_and_secret_scan(tmp_path: Path) -> None:
    sbom = tmp_path / "sbom.cdx.json"
    licences = tmp_path / "licences.json"
    result = _run_script(
        str(SBOM_SCRIPT),
        "--requirements",
        str(ROOT / "requirements.lock"),
        "--output",
        str(sbom),
    )
    assert result.returncode == 0, result.stderr
    result = _run_script(
        str(SUPPLY_CHAIN_SCRIPT),
        "--requirements",
        str(ROOT / "requirements.lock"),
        "--licences-out",
        str(licences),
        "--sbom",
        str(sbom),
        "--secret-scan",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "supply-chain checks passed" in result.stdout
    assert "sbom: valid CycloneDX 1.5" in result.stdout
    assert "secret scan: 0 findings" in result.stdout
    payload = json.loads(licences.read_text())
    assert payload["summary"]["denied"] == 0
    assert payload["summary"]["allowed"] > 0
    assert payload["summary"]["review"] == 4


def test_ci_workflow_is_lock_pinned_and_runs_supply_chain_checks() -> None:
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    workflow = yaml.safe_load(text)
    assert set(workflow["jobs"]) >= {"quality", "integration", "security-and-sbom"}
    assert workflow["permissions"] == {"contents": "read"}
    assert text.count("pip install -r requirements.lock") == 3
    assert text.count("pip install --no-deps -e .") == 2
    assert "pytest pytest-asyncio" not in text
    assert "generate_sbom.py --requirements requirements.lock" in text
    assert "scripts/check_supply_chain.py" in text
    assert "--licences-out dist/licence-inventory.json" in text
    assert "--sbom dist/sbom.cdx.json" in text
    assert "Secret scan" in text
    for job in workflow["jobs"].values():
        assert job["runs-on"] == "ubuntu-latest"
        assert job["timeout-minutes"] >= 10


def test_sops_age_template_and_staging_docs_are_secret_free() -> None:
    template = (ROOT / "deployment" / "staging" / ".sops.yaml.example").read_text()
    config = yaml.safe_load(template)
    rules = config["creation_rules"]
    assert rules and rules[0]["path_regex"] == r"deployment/staging/.*\.sops\.env$"
    assert rules[0]["encrypted_regex"] == "^(RAG_[A-Z0-9_]+)$"
    assert rules[0]["age"].startswith("age1")
    assert "PRIVATE KEY" not in template
    readme = (ROOT / "deployment" / "staging" / "README.md").read_text()
    assert ".sops.yaml.example" in readme
    assert "sops" in readme and "age" in readme


def test_final_deployment_and_operational_runbooks_exist() -> None:
    deployment_runbook = (
        ROOT / "docs" / "operations" / "2026-12-28-iter005-step2-deployment-runbook.md"
    )
    operational_runbook = (
        ROOT / "docs" / "operations" / "2026-12-28-iter005-step2-operational-runbook.md"
    )
    assert deployment_runbook.exists() and operational_runbook.exists()
    deployment_text = deployment_runbook.read_text()
    operational_text = operational_runbook.read_text()
    for token in (
        "deployment/compose.staging.yaml",
        "Caddyfile",
        "SOPS/age",
        "k8s_server_lint.sh",
        "helm",
        "Q-001",
    ):
        assert token in deployment_text
    for token in (
        "backup_restore_drill.sh",
        "k6",
        "Toxiproxy",
        "runbook",
        "Q-001",
    ):
        assert token.lower() in operational_text.lower()
