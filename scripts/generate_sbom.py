#!/usr/bin/env python3
"""Generate a deterministic CycloneDX 1.5 JSON SBOM.

With ``--requirements`` the component set is the exact pinned lock file, which
is deterministic and excludes venv-only test tooling. Without it, installed
distributions are enumerated instead (legacy behaviour).
"""

from __future__ import annotations

import argparse
import importlib.metadata as metadata
import json
import re
from pathlib import Path


def canonical_pypi_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def read_lock(path: Path) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "==" not in line:
            raise SystemExit(f"unpinned requirement in {path}: {line}")
        name, version = line.split("==", 1)
        entries.append((name.strip(), version.strip()))
    return entries


def _installed_entries() -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for dist in metadata.distributions():
        name = dist.metadata.get("Name")
        if name:
            entries.append((name, dist.version or "unknown"))
    return entries


def build_sbom(requirements: list[tuple[str, str]] | None = None) -> dict[str, object]:
    entries = sorted(
        requirements if requirements is not None else _installed_entries(),
        key=lambda item: item[0].lower(),
    )
    components = [
        {
            "type": "library",
            "name": name,
            "version": version,
            "purl": f"pkg:pypi/{canonical_pypi_name(name)}@{version}",
        }
        for name, version in entries
    ]
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "component": {"type": "application", "name": "rag-pipeline-performance-monitoring"},
        },
        "components": components,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="dist/sbom.cdx.json")
    parser.add_argument(
        "--requirements",
        default=None,
        help="pin the SBOM to this lock file instead of installed distributions",
    )
    args = parser.parse_args()
    requirements = read_lock(Path(args.requirements)) if args.requirements else None
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(build_sbom(requirements), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
