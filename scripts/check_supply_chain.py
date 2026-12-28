#!/usr/bin/env python3
"""Dependency licence, lock, SBOM and secret-supply-chain checks (stdlib only).

Checks are deterministic and never invent findings:
- requirements.lock must be fully pinned with no duplicate package names;
- installed distributions must match the lock (extra venv-only packages are
  reported for information, not failed);
- every locked package's declared licence is classified allowed / review /
  denied from installed package metadata, with a review list written out;
- an optional SBOM must be CycloneDX 1.5 and cover exactly the locked packages;
- optional secret-pattern scan reports matching file/line/pattern names only,
  never secret values;
- optional OSV lookup reports real public vulnerability IDs or an explicit
  ``unavailable`` status when the network lookup fails.
"""

from __future__ import annotations

import argparse
import importlib.metadata as metadata
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REQUIREMENTS = "requirements.lock"

# Patterns are assembled from fragments so this file never matches itself when
# scanned. The secret scan reports locations and pattern names only.
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_access_key_id", re.compile("AKIA" + r"[0-9A-Z]{16}")),
    ("private_key_block", re.compile("BEGIN " + r"(?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY")),
    ("age_secret_key", re.compile("AGE-SECRET-KEY-" + r"1[0-9A-Z]+")),
)
_SKIP_DIRS = {
    ".venv",
    ".git",
    "dist",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "htmlcov",
}
_SCAN_SUFFIXES = {".py", ".md", ".yaml", ".yml", ".json", ".toml", ".txt", ".env", ".sh", ".ini"}
_SCAN_NAMES = {".env", ".gitignore", ".pre-commit-config.yaml", "Caddyfile", "secrets.env.example"}

_DENIED_LICENCE_RE = re.compile(
    r"\bagpl\b|(?<!l)\bgpl\b|\bsspl\b|\bbusl\b|business source|commons clause|elastic license"
)
_REVIEW_LICENCE_RE = re.compile(
    r"\blgpl\b|\bmpl\b|\bmozilla public\b|\bunknown\b|\bunlicensed\b|"
    r"gnu lesser general public|\bno license\b"
)
_ALLOWED_LICENCE_RE = re.compile(
    r"\bmit\b|mit-0|\bbsd\b|bsd-[23]-clause|apache|psf|python software foundation|"
    r"python-2\.0|\bisc\b|cnri|zlib|\bzpl\b|unlicense|cc0"
)

_OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"
_OSV_VULN_URL = "https://api.osv.dev/v1/vulns/"


class SupplyChainError(RuntimeError):
    pass


def canonical_pypi_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_requirements(path: Path) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    seen: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "==" not in line or " " in line or ";" in line or "@" in line:
            raise SupplyChainError(
                f"{path}:{number}: requirement is not a simple name==version pin"
            )
        name, version = line.split("==", 1)
        if not name or not version or name != name.strip() or version != version.strip():
            raise SupplyChainError(f"{path}:{number}: malformed pinned requirement")
        key = canonical_pypi_name(name)
        if key in seen:
            raise SupplyChainError(f"{path}:{number}: duplicate package {name!r}")
        seen[key] = name
        entries.append((name, version))
    if not entries:
        raise SupplyChainError(f"{path}: no pinned requirements found")
    return entries


def _licence_text(dist: metadata.Distribution) -> tuple[str, list[str]]:
    expression = (dist.metadata.get("License-Expression") or "").strip()
    raw_license = re.sub(r"\s+", " ", (dist.metadata.get("License") or "")).strip()
    classifiers = [
        classifier.split(" :: ")[-1]
        for classifier in dist.metadata.get_all("Classifier") or []
        if classifier.startswith("License ::")
    ]
    return expression or raw_license, classifiers


def classify_licence(text: str) -> str:
    lowered = text.lower()
    if not lowered.strip():
        return "review"
    if _DENIED_LICENCE_RE.search(lowered):
        return "denied"
    if _REVIEW_LICENCE_RE.search(lowered):
        return "review"
    if _ALLOWED_LICENCE_RE.search(lowered):
        return "allowed"
    return "review"


def licence_inventory(requirements: list[tuple[str, str]]) -> list[dict[str, Any]]:
    inventory: list[dict[str, Any]] = []
    for name, locked_version in requirements:
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            inventory.append(
                {
                    "name": name,
                    "version": None,
                    "locked_version": locked_version,
                    "declared": "UNKNOWN",
                    "declared_source": "none",
                    "status": "review",
                }
            )
            continue
        expression, classifiers = _licence_text(dist)
        declared_source = "License-Expression" if dist.metadata.get("License-Expression") else ""
        if not declared_source and dist.metadata.get("License"):
            declared_source = "License"
        if not declared_source and dist.metadata.get_all("Classifier"):
            declared_source = "Classifier"
        combined = " ".join(part for part in [expression, *classifiers] if part)
        status = classify_licence(combined)
        declared = expression or ("; ".join(classifiers) if classifiers else "UNKNOWN")
        if len(declared) > 160:
            declared = declared[:157] + "..."
        inventory.append(
            {
                "name": name,
                "version": dist.version,
                "locked_version": locked_version,
                "declared": declared,
                "declared_source": declared_source or "none",
                "status": status,
            }
        )
    return inventory


def check_installed(requirements: list[tuple[str, str]]) -> dict[str, Any]:
    missing: list[str] = []
    mismatched: list[str] = []
    for name, locked_version in requirements:
        try:
            installed_version = metadata.version(name)
        except metadata.PackageNotFoundError:
            missing.append(name)
            continue
        if installed_version != locked_version:
            mismatched.append(f"{name}: lock={locked_version} installed={installed_version}")
    locked = {canonical_pypi_name(name) for name, _ in requirements}
    extras = sorted(
        {
            dist.metadata.get("Name") or ""
            for dist in metadata.distributions()
            if dist.metadata.get("Name")
            and canonical_pypi_name(dist.metadata["Name"]) not in locked
        }
    )
    return {"missing": missing, "mismatched": mismatched, "installed_not_locked": extras}


def validate_sbom(sbom_path: Path, requirements: list[tuple[str, str]]) -> list[str]:
    errors: list[str] = []
    try:
        payload = json.loads(sbom_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"SBOM could not be read as JSON: {exc}"]
    if payload.get("bomFormat") != "CycloneDX":
        errors.append("bomFormat is not CycloneDX")
    if payload.get("specVersion") != "1.5":
        errors.append("specVersion is not 1.5")
    components = payload.get("components")
    if not isinstance(components, list) or not components:
        errors.append("components must be a non-empty list")
        return errors
    sbom_versions: dict[str, str] = {}
    for index, component in enumerate(components):
        if not isinstance(component, dict):
            errors.append(f"component {index} is not an object")
            continue
        name = component.get("name")
        version = component.get("version")
        purl = component.get("purl")
        if not isinstance(name, str) or not name:
            errors.append(f"component {index} has no name")
            continue
        if not isinstance(version, str) or not version:
            errors.append(f"component {name} has no version")
            continue
        if not isinstance(purl, str) or not purl.startswith("pkg:pypi/"):
            errors.append(f"component {name} has no PyPI purl")
        key = canonical_pypi_name(name)
        if key in sbom_versions:
            errors.append(f"duplicate SBOM component {name}")
        sbom_versions[key] = version
    expected = {canonical_pypi_name(name): version for name, version in requirements}
    for key in sorted(set(expected) - set(sbom_versions)):
        errors.append(f"locked package missing from SBOM: {key}")
    for key in sorted(set(sbom_versions) - set(expected)):
        errors.append(f"SBOM contains unlocked package: {key}")
    for key in sorted(set(expected) & set(sbom_versions)):
        if expected[key] != sbom_versions[key]:
            errors.append(
                f"SBOM version mismatch for {key}: lock={expected[key]} sbom={sbom_versions[key]}"
            )
    return errors


def secret_scan(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    root = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in _SKIP_DIRS]
        for filename in filenames:
            path = Path(dirpath) / filename
            if path.suffix.lower() not in _SCAN_SUFFIXES and filename not in _SCAN_NAMES:
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if b"\x00" in data:
                continue
            text = data.decode("utf-8", errors="ignore")
            for line_number, line in enumerate(text.splitlines(), start=1):
                for pattern_name, pattern in _SECRET_PATTERNS:
                    if pattern.search(line):
                        findings.append(
                            {
                                "path": str(path.relative_to(root)),
                                "line": line_number,
                                "pattern": pattern_name,
                            }
                        )
    return findings


def query_osv(requirements: list[tuple[str, str]], timeout: float = 30.0) -> dict[str, Any]:
    queries = [
        {"package": {"ecosystem": "PyPI", "name": name}, "version": version}
        for name, version in requirements
    ]
    request = urllib.request.Request(
        _OSV_BATCH_URL,
        data=json.dumps({"queries": queries}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        return {
            "status": "unavailable",
            "reason": f"OSV query failed: {type(exc).__name__}: {exc}",
            "findings": [],
        }
    results = payload.get("results") or []
    findings: list[dict[str, Any]] = []
    for (name, version), result in zip(requirements, results, strict=False):
        for vuln in (result or {}).get("vulns") or []:
            findings.append(
                {
                    "package": name,
                    "version": version,
                    "id": vuln.get("id"),
                    "modified": vuln.get("modified"),
                }
            )
    return {"status": "ok", "reason": "", "findings": findings}


def _fetch_osv_details(
    vuln_id: str, package: str | None = None, timeout: float = 20.0
) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{_OSV_VULN_URL}{vuln_id}", headers={"Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        return {"id": vuln_id, "detail_status": f"unavailable: {type(exc).__name__}"}
    severities = [
        item.get("score")
        for item in payload.get("severity") or []
        if isinstance(item, dict) and item.get("score")
    ]
    fixed_versions: set[str] = set()
    target = canonical_pypi_name(package) if package else None
    for affected in payload.get("affected") or []:
        if not isinstance(affected, dict):
            continue
        pkg = affected.get("package") or {}
        if target and canonical_pypi_name(str(pkg.get("name") or "")) != target:
            continue
        for version_range in affected.get("ranges") or []:
            if not isinstance(version_range, dict):
                continue
            for event in version_range.get("events") or []:
                if isinstance(event, dict) and event.get("fixed"):
                    fixed_versions.add(str(event["fixed"]))
    return {
        "id": vuln_id,
        "aliases": payload.get("aliases") or [],
        "summary": payload.get("summary") or "",
        "severity": severities,
        "fixed_versions": sorted(fixed_versions),
        "detail_status": "ok",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requirements", default=DEFAULT_REQUIREMENTS)
    parser.add_argument("--licences-out", default=None)
    parser.add_argument("--sbom", default=None, help="validate a CycloneDX SBOM against the lock")
    parser.add_argument("--secret-scan", action="store_true")
    parser.add_argument(
        "--osv", action="store_true", help="optional public OSV vulnerability lookup"
    )
    parser.add_argument("--root", default=str(REPO_ROOT))
    args = parser.parse_args(argv)

    failures: list[str] = []
    try:
        requirements = parse_requirements(Path(args.requirements))
    except (OSError, SupplyChainError) as exc:
        print(f"FAIL lock: {exc}")
        return 1
    print(f"lock: {len(requirements)} pinned packages, no duplicates")

    installed = check_installed(requirements)
    if installed["missing"]:
        failures.append(f"missing installed packages: {', '.join(installed['missing'])}")
    if installed["mismatched"]:
        failures.append(f"installed version mismatches: {', '.join(installed['mismatched'])}")
    print(
        "installed: "
        f"{len(requirements) - len(installed['missing']) - len(installed['mismatched'])} matched, "
        f"{len(installed['missing'])} missing, {len(installed['mismatched'])} mismatched, "
        f"{len(installed['installed_not_locked'])} not in lock"
    )
    if installed["installed_not_locked"]:
        print("  installed but not locked: " + ", ".join(installed["installed_not_locked"]))

    inventory = licence_inventory(requirements)
    counts = {status: 0 for status in ("allowed", "review", "denied")}
    for item in inventory:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    review = [item for item in inventory if item["status"] == "review"]
    denied = [item for item in inventory if item["status"] == "denied"]
    print(
        f"licences: allowed={counts['allowed']} review={counts['review']} denied={counts['denied']}"
    )
    for item in review:
        print(f"  review: {item['name']}=={item['version']} {item['declared']}")
    for item in denied:
        print(f"  denied: {item['name']}=={item['version']} {item['declared']}")
        failures.append(f"denied licence: {item['name']} {item['declared']}")
    if args.licences_out:
        output = Path(args.licences_out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(
                {
                    "requirements": str(args.requirements),
                    "summary": counts,
                    "packages": inventory,
                    "installed_not_locked": installed["installed_not_locked"],
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"wrote {output}")

    if args.sbom:
        sbom_errors = validate_sbom(Path(args.sbom), requirements)
        if sbom_errors:
            failures.extend(f"SBOM: {error}" for error in sbom_errors)
            print(f"sbom: INVALID ({len(sbom_errors)} errors)")
        else:
            print(f"sbom: valid CycloneDX 1.5 covering all {len(requirements)} locked packages")

    if args.secret_scan:
        findings = secret_scan(Path(args.root))
        print(f"secret scan: {len(findings)} findings")
        for finding in findings:
            print(f"  {finding['path']}:{finding['line']} [{finding['pattern']}]")
            failures.append(
                f"secret pattern {finding['pattern']} at {finding['path']}:{finding['line']}"
            )

    if args.osv:
        osv = query_osv(requirements)
        if osv["status"] != "ok":
            print(f"osv: unavailable ({osv['reason']})")
            failures.append("osv lookup unavailable")
        else:
            findings = osv["findings"]
            details = {
                finding["id"]: _fetch_osv_details(finding["id"], finding["package"])
                for finding in findings
            }
            # OSV lists the same advisory once per source database (GHSA/PYSEC);
            # collapse records that share any identifier.
            groups: list[dict[str, Any]] = []
            for finding in findings:
                detail = details.get(finding["id"], {})
                identifiers = {
                    str(item) for item in {finding["id"], *(detail.get("aliases") or [])}
                }
                lowered = {identifier.lower() for identifier in identifiers}
                group = next(
                    (item for item in groups if item["identifiers"] & lowered),
                    None,
                )
                if group is None:
                    group = {
                        "identifiers": set(),
                        "record": {
                            "package": finding["package"],
                            "version": finding["version"],
                            "aliases": set(),
                            "summary": "",
                            "fixed_versions": [],
                            "severity": [],
                        },
                    }
                    groups.append(group)
                group["identifiers"] |= lowered
                record = group["record"]
                record["aliases"] |= identifiers
                if not record["summary"]:
                    record["summary"] = detail.get("summary", "")
                if not record["fixed_versions"]:
                    record["fixed_versions"] = detail.get("fixed_versions", [])
                if not record["severity"]:
                    record["severity"] = detail.get("severity", [])
            print(f"osv: {len(groups)} unique advisory records")
            for group in groups:
                record = group["record"]
                fixed = ",".join(record["fixed_versions"]) or "not listed"
                aliases = ",".join(sorted(record["aliases"]))
                print(
                    f"  {record['package']}=={record['version']} {aliases} "
                    f"fixed={fixed} {record['summary']}".rstrip()
                )
            if groups:
                failures.append(f"{len(groups)} unique OSV advisories found")

    if failures:
        print("FAILURES:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print("supply-chain checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
