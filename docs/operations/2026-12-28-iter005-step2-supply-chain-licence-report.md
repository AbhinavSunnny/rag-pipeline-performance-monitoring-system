# ITER-005 Step 2 — Dependency Licence and Supply-Chain Report

| Field | Value |
|---|---|
| Status | **Approved as part of ITER-005 Step 2 (2026-12-28) with limitations carried forward; licence/OSV review remains outstanding; no dependency upgrades applied** (generated 2026-12-28) |
| Basis | `requirements.lock` (104 pinned packages), installed distribution metadata in `.venv`, generated CycloneDX 1.5 SBOM, public OSV API query |
| Tools | `scripts/generate_sbom.py`, `scripts/check_supply_chain.py` (stdlib only; no new tooling installed); no package upgrades, no waivers and no licence obligations assumed acceptable |

## 1. Method and commands (actual)

```bash
.venv/bin/python scripts/generate_sbom.py --requirements requirements.lock --output /tmp/sbom.cdx.json
.venv/bin/python scripts/check_supply_chain.py --requirements requirements.lock \
  --licences-out /tmp/licences.json --sbom /tmp/sbom.cdx.json --secret-scan
.venv/bin/python scripts/check_supply_chain.py --requirements requirements.lock --osv
```

- Lock validation: 104 pinned `name==version` lines, no duplicates, no ranged/URL requirements.
- Installed consistency: 104 matched, 0 missing, 0 version mismatches; `pip check` reported no broken requirements.
- Installed-but-not-locked in the local dev venv (22): `Jinja2`, `altair`, `attrs`, `axe-playwright-python`, `greenlet`, `itsdangerous`, `jsonschema`, `jsonschema-specifications`, `numpy`, `pandas`, `pillow`, `pip`, `playwright`, `protobuf`, `pyarrow`, `pydeck`, `python-multipart`, `referencing`, `rpds-py`, `streamlit`, `watchdog`, `websockets`. These are pip plus venv-only UI/browser tooling previously installed without lock changes; the lock-based SBOM excludes them.
- SBOM: valid CycloneDX 1.5 JSON covering all 104 locked packages (deterministic; generated twice, identical bytes); `metadata.component.name` is `rag-pipeline-performance-monitoring`.
- Secret-pattern scan: 0 findings across the repository (patterns: AWS access-key ID shape, private-key block header, age secret-key prefix; locations only, never values).

## 2. Licence review summary

| Status | Count | Meaning |
|---|---:|---|
| allowed | 100 | Declared MIT/BSD/Apache/PSF/Python/CNRI/MIT-0 style permissive licence |
| review | 4 | Weak-copyleft or Mozilla-style terms requiring owner/legal confirmation before distribution |
| denied | 0 | No AGPL/GPL/SSPL/BUSL/Commons Clause/Elastic licence found in the lock |

Review items (all pre-existing in the lock, none introduced by the Step 2 parser additions):

| Package | Version | Declared licence | Note |
|---|---|---|---|
| psycopg | 3.3.11 | LGPL-3.0-only | PostgreSQL driver; weak copyleft — confirm dynamic-linking / distribution obligations and notices |
| psycopg-binary | 3.3.11 | LGPL-3.0-only | Bundled binary wheel for psycopg; same LGPL-3.0-only review |
| certifi | 2026.11.20 | MPL-2.0 | CA bundle package; file-level copyleft — confirm notice obligations |
| pathspec | 1.1.1 | Mozilla Public License 2.0 (MPL 2.0) | Pre-commit/ruff dependency; same MPL-2.0 review |

Classification uses package-declared metadata (PEP 639 `License-Expression`, legacy `License` text, or `License ::` classifiers). The new parser dependencies resolve as: pypdf (BSD-3-Clause), python-docx (MIT), trafilatura (Apache-2.0), lxml (BSD-3-Clause), markdown-it-py (MIT), tiktoken (MIT), courlan (Apache-2.0), dateparser (BSD-3-Clause), htmldate (Apache-2.0), mdurl (MIT), pytz (MIT), regex (Apache-2.0 AND CNRI-Python), tzlocal (MIT) — all `allowed`.

## 3. OSV vulnerability lookup (actual, optional `--osv`)

The public OSV `querybatch` API returned 19 raw records, collapsing to **10 unique advisories** sharing GHSA/PYSEC/CVE identifiers:

| Package | Version | Advisory IDs | Fixed version(s) reported by OSV | Summary |
|---|---|---|---|---|
| cryptography | 46.0.7 | GHSA-537c-gmf6-5ccf | 48.0.1 | Vulnerable OpenSSL included in cryptography wheels |
| cryptography | 46.0.7 | CVE-2026-69247, GHSA-g6cj-pr64-35w5, PYSEC-2026-3552 | 50.0.0 | PKCS#7 EnvelopedData decryption exposes a Bleichenbacher oracle through distinguishable errors and timing |
| cryptography | 46.0.7 | CVE-2026-69249, GHSA-jwv3-5hgf-82ww, PYSEC-2026-3553 | 49.0.0 | Duplicate self-signed intermediates can cause exponential path-building |
| cryptography | 46.0.7 | CVE-2026-69248, GHSA-m2h6-j472-rp4c, PYSEC-2026-3554 | 49.0.0 | Verifier accepts wildcard DNS names allowing escape from permittedSubtrees |
| pytest | 8.4.2 | CVE-2025-71176, GHSA-6w46-j5rx-g56g, PYSEC-2026-1845 | 9.0.3 | pytest has vulnerable tmpdir handling |
| starlette | 0.52.1 | CVE-2026-54283, GHSA-82w8-qh3p-5jfq, PYSEC-2026-249 | 1.3.1 | `request.form()` limits silently ignored for `application/x-www-form-urlencoded` enable DoS |
| starlette | 0.52.1 | CVE-2026-48710, GHSA-86qp-5c8j-p5mr, PYSEC-2026-161, X41-2026-002 | 1.0.1 | Missing Host header validation poisons `request.url.path`, bypassing path-based security checks |
| starlette | 0.52.1 | CVE-2026-54282, GHSA-jp82-jpqv-5vv3, PYSEC-2026-248 | 1.3.0 | Unvalidated request path concatenated into authority poisons `request.url.hostname` |
| starlette | 0.52.1 | CVE-2026-48818, GHSA-wqp7-x3pw-xc5r, PYSEC-2026-2281 | 1.1.0 | SSRF and NTLM credential theft via UNC paths in `StaticFiles` on Windows |
| starlette | 0.52.1 | CVE-2026-48817, GHSA-x746-7m8f-x49c, PYSEC-2026-2280 | 1.1.0 | Arbitrary HTTP method dispatched to `HTTPEndpoint` attributes via `getattr` |

Fixed versions above are reproduced exactly as returned by the OSV API on the run date; the OSV records for starlette list fixed values that do not match the pinned 0.x line, so version selection needs owner review against OSV details before any upgrade. No dependency was upgraded, downgraded or waived in this pass: `requirements.lock` changes are limited to the approved parser libraries and their transitive dependencies (§4).

## 4. Lock changes in this pass

Added 13 approved TD-14 parser packages: `courlan==1.5.0`, `dateparser==1.5.1`, `htmldate==1.11.0`, `lxml==6.2.1`, `markdown-it-py==4.4.0`, `mdurl==0.1.2`, `pypdf==7.4.2`, `python-docx==1.2.0`, `pytz==2026.6`, `regex==2026.12.31`, `tiktoken==0.14.0`, `trafilatura==2.4.0`, `tzlocal==5.4.5`. No existing pin changed.

## 5. CI and hosted execution

- `.github/workflows/ci.yml` `security-and-sbom` job now generates the lock-based SBOM, runs `scripts/check_supply_chain.py` with licence output + SBOM validation, runs the secret-pattern scan, and uploads `dist/sbom.cdx.json` and `dist/licence-inventory.json`. All jobs install exactly `requirements.lock` and `pip install --no-deps -e .`.
- YAML parses and the workflow was statically validated; local equivalents of all three jobs were executed (`scripts/run_checks.sh --integration` exit 0; SBOM/licence/secret checks exit 0).
- **Hosted CI run not executed (explicit blockage):** the project directory is not a Git repository; the enclosing home-directory worktree has no commits and no configured remote; `gh auth status` reports no logged-in GitHub host. No commit/push was performed; hosted artifact publication is therefore unverified.
- `pip-audit`, Trivy and Syft (named in TD-18) are not installed; OSV lookup through the stdlib script provided the vulnerability evidence without adding tooling.

## 6. Actions requested from owner

1. Accept or reject the four `review` licence items (LGPL-3.0-only psycopg/psycopg-binary; MPL-2.0 certifi/pathspec) with legal/distribution guidance.
2. Decide whether to schedule dependency upgrades for the 10 OSV advisories (cryptography, pytest, starlette), which requires an approved lock change; none is applied now.
3. Authorise a Git repository/remote/CI activation if hosted CI evidence and SBOM publication are required.

## 7. Full locked-package licence inventory (generated)

| Package | Version | Declared licence | Status |
|---|---|---|---|
| alembic | 1.20.1 | MIT | allowed |
| amqp | 5.4.2 | BSD | allowed |
| annotated-doc | 0.0.7 | MIT | allowed |
| annotated-types | 0.8.0 | MIT | allowed |
| anyio | 4.16.0 | MIT | allowed |
| asgiref | 3.14.0 | BSD-3-Clause | allowed |
| billiard | 4.3.2 | BSD | allowed |
| celery | 5.5.3 | BSD-3-Clause | allowed |
| certifi | 2026.11.20 | MPL-2.0 | review |
| cffi | 2.1.1 | MIT-0 | allowed |
| cfgv | 3.5.0 | MIT | allowed |
| charset-normalizer | 3.5.3 | MIT | allowed |
| click | 8.5.1 | BSD-3-Clause | allowed |
| click-didyoumean | 0.3.1 | MIT | allowed |
| click-plugins | 1.1.1.2 | New BSD | allowed |
| click-repl | 0.4.1 | MIT | allowed |
| courlan | 1.5.0 | Apache-2.0 | allowed |
| coverage | 7.18.1 | Apache-2.0 | allowed |
| cryptography | 46.0.7 | Apache-2.0 OR BSD-3-Clause | allowed |
| dateparser | 1.5.1 | BSD-3-Clause | allowed |
| distlib | 0.4.5 | Python-2.0.1 | allowed |
| docker | 7.2.0 | Apache-2.0 | allowed |
| fastapi | 0.128.8 | MIT | allowed |
| filelock | 4.7.0 | MIT | allowed |
| googleapis-common-protos | 1.76.0 | Apache-2.0 | allowed |
| h11 | 0.16.0 | MIT | allowed |
| htmldate | 1.11.0 | Apache-2.0 | allowed |
| httpcore | 1.0.9 | BSD-3-Clause | allowed |
| httpx | 0.29.0 | BSD-3-Clause | allowed |
| identify | 2.6.20 | MIT | allowed |
| idna | 3.22 | BSD-3-Clause | allowed |
| iniconfig | 2.3.1 | MIT | allowed |
| kombu | 5.5.4 | BSD-3-Clause | allowed |
| librt | 0.17.0 | MIT | allowed |
| lxml | 6.2.1 | BSD-3-Clause | allowed |
| Mako | 1.4.3 | MIT | allowed |
| markdown-it-py | 4.4.0 | MIT License | allowed |
| MarkupSafe | 3.0.4 | BSD-3-Clause | allowed |
| mdurl | 0.1.2 | MIT License | allowed |
| mypy | 1.20.2 | MIT | allowed |
| mypy_extensions | 1.2.0 | MIT | allowed |
| narwhals | 2.31.0 | MIT | allowed |
| nodeenv | 1.12.0 | BSD | allowed |
| opentelemetry-api | 1.46.2 | Apache-2.0 | allowed |
| opentelemetry-exporter-http-transport | 0.67b2 | Apache-2.0 | allowed |
| opentelemetry-exporter-otlp-common | 0.67b2 | Apache-2.0 | allowed |
| opentelemetry-exporter-otlp-proto-common | 1.46.2 | Apache-2.0 | allowed |
| opentelemetry-exporter-otlp-proto-http | 1.46.2 | Apache-2.0 | allowed |
| opentelemetry-instrumentation | 0.67b2 | Apache-2.0 | allowed |
| opentelemetry-instrumentation-asgi | 0.67b2 | Apache-2.0 | allowed |
| opentelemetry-instrumentation-celery | 0.67b2 | Apache-2.0 | allowed |
| opentelemetry-instrumentation-fastapi | 0.67b2 | Apache-2.0 | allowed |
| opentelemetry-instrumentation-httpx | 0.67b2 | Apache-2.0 | allowed |
| opentelemetry-instrumentation-sqlalchemy | 0.67b2 | Apache-2.0 | allowed |
| opentelemetry-proto | 1.46.2 | Apache-2.0 | allowed |
| opentelemetry-sdk | 1.46.2 | Apache-2.0 | allowed |
| opentelemetry-semantic-conventions | 0.67b2 | Apache-2.0 | allowed |
| opentelemetry-util-http | 0.67b2 | Apache-2.0 | allowed |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | allowed |
| pathspec | 1.1.1 | Mozilla Public License 2.0 (MPL 2.0) | review |
| platformdirs | 4.16.0 | MIT | allowed |
| plotly | 6.9.0 | MIT | allowed |
| pluggy | 1.7.0 | MIT | allowed |
| pre_commit | 4.7.0 | MIT | allowed |
| prompt_toolkit | 3.0.53 | BSD License | allowed |
| psycopg | 3.3.11 | LGPL-3.0-only | review |
| psycopg-binary | 3.3.11 | LGPL-3.0-only | review |
| pycparser | 3.12 | BSD-3-Clause | allowed |
| pydantic | 2.14.4 | MIT | allowed |
| pydantic-settings | 2.16.4 | MIT | allowed |
| pydantic_core | 2.50.5 | MIT | allowed |
| Pygments | 2.21.1 | BSD-2-Clause | allowed |
| pypdf | 7.4.2 | BSD-3-Clause | allowed |
| pytest | 8.4.2 | MIT | allowed |
| pytest-asyncio | 1.5.0 | Apache-2.0 | allowed |
| pytest-cov | 6.3.0 | MIT | allowed |
| python-dateutil | 4.0.0 | BSD-3-Clause | allowed |
| python-discovery | 1.9.16 | MIT | allowed |
| python-docx | 1.2.0 | MIT | allowed |
| python-dotenv | 1.2.5 | BSD-3-Clause | allowed |
| pytz | 2026.6 | MIT | allowed |
| PyYAML | 6.0.5 | MIT | allowed |
| redis | 6.4.0 | MIT | allowed |
| regex | 2026.12.31 | Apache-2.0 AND CNRI-Python | allowed |
| requests | 2.34.2 | Apache-2.0 | allowed |
| ruff | 0.17.8 | MIT | allowed |
| setuptools | 84.2.1 | MIT | allowed |
| SQLAlchemy | 2.0.59 | MIT | allowed |
| starlette | 0.52.1 | BSD-3-Clause | allowed |
| structlog | 25.5.0 | MIT OR Apache-2.0 | allowed |
| testcontainers | 4.16.0 | Apache-2.0 | allowed |
| tiktoken | 0.14.0 | MIT License Copyright (c) 2022 OpenAI, Shantanu Jain Permission is hereby granted, free... | allowed |
| trafilatura | 2.4.0 | Apache-2.0 | allowed |
| typing-inspection | 0.4.5 | MIT | allowed |
| typing_extensions | 4.16.0 | PSF-2.0 | allowed |
| tzdata | 2026.6 | Apache-2.0 | allowed |
| tzlocal | 5.4.5 | MIT | allowed |
| urllib3 | 2.8.1 | MIT | allowed |
| uvicorn | 0.58.0 | BSD-3-Clause | allowed |
| vine | 5.1.0 | BSD | allowed |
| virtualenv | 21.19.0 | MIT | allowed |
| wcwidth | 0.9.6 | MIT License | allowed |
| wheel | 0.48.0 | MIT | allowed |
| wrapt | 2.5.2 | BSD-2-Clause | allowed |
