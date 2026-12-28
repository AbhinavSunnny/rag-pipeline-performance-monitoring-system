"""ITER-006 Step 2 — approved real external source fetcher and connectors.

Implements the owner-approved D3 HTTPS allow-list, exact source pins, snapshot
limits and content-type checks for the three active real sources (PostgreSQL,
Prometheus, OpenTelemetry). FastAPI and Docker remain deferred pending
candidates and are never fetched here.

Only existing locked libraries are used: ``httpx`` for HTTPS, ``lxml`` for HTML
link/title extraction and the standard library for hashing/manifests.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

USER_AGENT = "Project08-RAG-SourceFetcher/1.0 (local-development; approved pinned docs)"
MAX_REDIRECTS = 5
DEFAULT_TIMEOUT_SECONDS = 30.0

# D-089 owner-approved exact HTTPS host allow-list (no wildcards, no plain HTTP).
APPROVED_HTTPS_ALLOWLIST = frozenset(
    {
        "fastapi.tiangolo.com",
        "www.postgresql.org",
        "git.postgresql.org",
        "docs.docker.com",
        "opentelemetry.io",
        "prometheus.io",
        "github.com",
        "raw.githubusercontent.com",
    }
)

# Owner-approved snapshot policy (ITER-006 Step 2).
SNAPSHOT_MAX_PAGES = 200
SNAPSHOT_MAX_PAGE_BYTES = 1 * 1024 * 1024
SNAPSHOT_MAX_TOTAL_BYTES = 5 * 1024 * 1024
ALLOWED_CONTENT_TYPES = frozenset({"text/html", "text/plain", "text/markdown"})

DEFAULT_DNS_RESOLVER: Callable[[str], list[str]] | None = None


class SourceFetchError(RuntimeError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class SourcePage:
    canonical_url: str
    title: str
    filename: str
    mime_type: str
    content: bytes
    digest: str
    doc_type: str = "txt"


@dataclass(frozen=True)
class SourceArtefact:
    name: str
    canonical_url: str
    mime_type: str
    content: bytes
    digest: str


@dataclass(frozen=True)
class FetchedSource:
    pages: tuple[SourcePage, ...]
    artefacts: tuple[SourceArtefact, ...]
    discovered_page_count: int
    selected_page_count: int
    truncated: bool
    notes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ApprovedSourceSpec:
    name: str
    publisher: str
    canonical_location: str
    version_label: str
    commit_sha: str
    licence_spdx: str
    licence_reference: str
    update_cadence: str
    allowed_use_note: str
    active: bool = True


@dataclass(frozen=True)
class DeferredSourceSpec:
    name: str
    publisher: str
    canonical_location: str
    version_label: str
    commit_sha: str
    update_cadence: str
    allowed_use_note: str


POSTGRESQL_NOTICE = (
    "Portions Copyright © 1996-2026, PostgreSQL Global Development Group. "
    "Portions Copyright © 1994, The Regents of the University of California. "
    "Permission to use, copy, modify, and distribute this software and its "
    "documentation for any purpose, without fee, and without a written agreement "
    "is hereby granted, provided that the above copyright notice and this paragraph "
    "and the following two paragraphs appear in all copies. "
    "IN NO EVENT SHALL THE UNIVERSITY OF CALIFORNIA BE LIABLE TO ANY PARTY FOR "
    "DIRECT, INDIRECT, SPECIAL, INCIDENTAL, OR CONSEQUENTIAL DAMAGES, INCLUDING "
    "LOST PROFITS, ARISING OUT OF THE USE OF THIS SOFTWARE AND ITS DOCUMENTATION, "
    "EVEN IF THE UNIVERSITY OF CALIFORNIA HAS BEEN ADVISED OF THE POSSIBILITY OF "
    "SUCH DAMAGE. THE UNIVERSITY OF CALIFORNIA SPECIFICALLY DISCLAIMS ANY "
    "WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF "
    "MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE. THE SOFTWARE PROVIDED "
    'HEREUNDER IS ON AN "AS-IS" BASIS, AND THE UNIVERSITY OF CALIFORNIA HAS NO '
    "OBLIGATIONS TO PROVIDE MAINTENANCE, SUPPORT, UPDATES, ENHANCEMENTS, OR "
    "MODIFICATIONS."
)

PROMETHEUS_NOTICE = (
    "Prometheus documentation: content and static site generator. "
    "Copyright 2014-2025 The Prometheus Authors (preserved; the upstream site "
    "footer states 2014-2026 — the known discrepancy is preserved for review). "
    "This product includes software developed at SoundCloud Ltd. "
    "(http://soundcloud.com/). Uses code from npm packages per the repository "
    "NOTICE and package.json/package-lock.json at the pinned commit."
)

OPENTELEMETRY_ATTRIBUTION = (
    "OpenTelemetry documentation content licensed under Creative Commons "
    "Attribution 4.0 International (CC BY 4.0): "
    "https://creativecommons.org/licenses/by/4.0/ — creator/rightsholder: "
    "OpenTelemetry Authors (OpenTelemetry project, CNCF). Copyright and licence "
    "notices retained from the pinned repository LICENSE. Modifications are "
    "indicated: pages are extracted, chunked and embedded for local-development "
    "retrieval/answering with citations. No endorsement by the OpenTelemetry "
    "project or CNCF is implied. Software/specification licence remains Apache-2.0."
)

APPROVED_REAL_SOURCES: dict[str, ApprovedSourceSpec] = {
    "PostgreSQL": ApprovedSourceSpec(
        name="PostgreSQL",
        publisher="PostgreSQL Global Development Group",
        canonical_location="https://www.postgresql.org/docs/19/",
        version_label="19.0",
        commit_sha="5c839a2a08b9b87a349be97371fac6c5a2873b10",
        licence_spdx="PostgreSQL",
        licence_reference="https://www.postgresql.org/docs/19/legalnotice.html",
        update_cadence="manual",
        allowed_use_note=(
            "PostgreSQL 19.0 documentation (tag REL_19_0, commit "
            "5c839a2a08b9b87a349be97371fac6c5a2873b10). PostgreSQL Licence; "
            "SPDX identifier confirmation remains an open follow-up. "
            "Observe the complete required notice and grant in all copies: "
            + POSTGRESQL_NOTICE
            + " Version-specific legal reference: "
            "https://www.postgresql.org/docs/19/legalnotice.html (not /docs/current/). "
            "No endorsement or trademark rights (PostgreSQL is a registered trademark "
            "of the PostgreSQL Community Association of Canada). Local development/"
            "testing only; manual approval-bound synchronisation only."
        ),
    ),
    "Prometheus": ApprovedSourceSpec(
        name="Prometheus",
        publisher="The Prometheus Authors",
        canonical_location="https://github.com/prometheus/docs",
        version_label="commit-2397028e2a89",
        commit_sha="2397028e2a89442aa38efd02d61b3c7cdff32b96",
        licence_spdx="Apache-2.0",
        licence_reference=(
            "https://github.com/prometheus/docs/blob/"
            "2397028e2a89442aa38efd02d61b3c7cdff32b96/LICENSE"
        ),
        update_cadence="manual",
        allowed_use_note=(
            "Scope: local documentation content under docs/ of repository "
            "prometheus/docs at immutable commit "
            "2397028e2a89442aa38efd02d61b3c7cdff32b96 only. Apache-2.0 per "
            "dedicated docs-repository LICENSE, README and NOTICE at the pin. "
            + PROMETHEUS_NOTICE
            + " LICENSE and NOTICE preserved as snapshot artefacts; modified/"
            "derived material (extraction, chunking, embeddings) is indicated. "
            "Excluded: prometheus/prometheus external docs, prometheus/alertmanager "
            "external docs, prometheus/governance content, blog/ and public/ assets, "
            "and any claim of a complete prometheus.io site snapshot. No endorsement "
            "or trademark permission is implied. Local development/testing only; "
            "manual approval-bound synchronisation only."
        ),
    ),
    "OpenTelemetry": ApprovedSourceSpec(
        name="OpenTelemetry",
        publisher="OpenTelemetry Authors (CNCF)",
        canonical_location="https://github.com/open-telemetry/opentelemetry.io",
        version_label="2026.09",
        commit_sha="f1a074a1d8dc390c2abcac98ad671f38d0c73d88",
        licence_spdx="CC-BY-4.0",
        licence_reference=(
            "https://github.com/open-telemetry/opentelemetry.io/blob/"
            "f1a074a1d8dc390c2abcac98ad671f38d0c73d88/LICENSE"
        ),
        update_cadence="manual",
        allowed_use_note=(
            "OpenTelemetry documentation repository open-telemetry/opentelemetry.io "
            "release 2026.09 at immutable commit "
            "f1a074a1d8dc390c2abcac98ad671f38d0c73d88; content/en/docs markdown "
            "documentation only (partials under _includes excluded, 200-page snapshot "
            "limit applied). "
            + OPENTELEMETRY_ATTRIBUTION
            + " Excluded: unverified third-party material, logos and trademark assets. "
            "Local development/testing only; manual approval-bound synchronisation only."
        ),
    ),
}

DEFERRED_SOURCES: dict[str, DeferredSourceSpec] = {
    "FastAPI": DeferredSourceSpec(
        name="FastAPI",
        publisher="FastAPI project (Sebastián Ramírez)",
        canonical_location="https://fastapi.tiangolo.com/",
        version_label="0.169.1",
        commit_sha="daed8bb9bb6b89cfff877aa7014fe82d6352add1",
        update_cadence="manual",
        allowed_use_note=(
            "DEFERRED pending candidate (D-097 owner decision): FastAPI is deferred "
            "from ITER-006 Step 2 and remains disabled/pending verification. "
            "Candidate metadata preserved: docs https://fastapi.tiangolo.com/; repo "
            "https://github.com/fastapi/fastapi; candidate release 0.169.1 commit "
            "daed8bb9bb6b89cfff877aa7014fe82d6352add1; software licence MIT; "
            "documentation-content licence UNVERIFIED (HOLD under D-092) — not "
            "approved for fetch or ingestion."
        ),
    ),
    "Docker": DeferredSourceSpec(
        name="Docker",
        publisher="Docker Inc.",
        canonical_location="https://docs.docker.com/",
        version_label="main-5103ce13ce3c",
        commit_sha="5103ce13ce3cd0bf242f0bc278d2fe2f50e21e60",
        update_cadence="manual",
        allowed_use_note=(
            "DEFERRED pending candidate (D-097 owner decision): Docker is deferred "
            "from ITER-006 Step 2 and remains disabled/pending verification. "
            "Candidate metadata preserved: docs https://docs.docker.com/; repo "
            "https://github.com/docker/docs; candidate dated snapshot main commit "
            "5103ce13ce3cd0bf242f0bc278d2fe2f50e21e60 (2026-12-28); repository "
            "licence Apache-2.0; published documentation-content licence UNVERIFIED "
            "(HOLD under D-092) — not approved for fetch or ingestion."
        ),
    ),
}

KNOWN_LICENCE_DIGESTS = {
    "PostgreSQL/COPYRIGHT": ("3d6af92ff8a4c2cdf69afb1cf44edea727922f5cd0cf8b5f72b11cdecac8fdfd"),
    "Prometheus/LICENSE": ("c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"),
    "OpenTelemetry/LICENSE": ("6f9997b6f85f473f853aeef19b5f16504dd228ba99cee70e5a19211df947a2b3"),
}


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalise_content_type(value: str | None) -> str:
    if not value:
        return ""
    return value.split(";", 1)[0].strip().lower()


def resolve_host_ips(hostname: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise SourceFetchError(
            "dns_resolution_failed", f"could not resolve approved host {hostname}"
        ) from exc
    addresses: list[str] = []
    for info in infos:
        address = str(info[4][0]).split("%", 1)[0]
        if address not in addresses:
            addresses.append(address)
    return addresses


def validate_source_url(
    url: str,
    *,
    dns_resolver: Callable[[str], list[str]] | None = None,
) -> str:
    if not isinstance(url, str) or not url.strip() or any(ch.isspace() for ch in url):
        raise SourceFetchError("invalid_source_url", "source URL is empty or malformed")
    parsed = urlsplit(url)
    if parsed.scheme != "https":
        raise SourceFetchError("insecure_source_url", "only HTTPS source URLs are allowed")
    if parsed.username is not None or parsed.password is not None:
        raise SourceFetchError("invalid_source_url", "source URL must not include userinfo")
    if parsed.fragment:
        raise SourceFetchError("invalid_source_url", "source URL must not include a fragment")
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise SourceFetchError("invalid_source_url", "source URL has no hostname")
    if parsed.port not in (None, 443):
        raise SourceFetchError("invalid_source_url", "only the default HTTPS port is allowed")
    if hostname not in APPROVED_HTTPS_ALLOWLIST:
        raise SourceFetchError(
            "host_not_allowed", f"host {hostname!r} is not in the approved HTTPS allow-list"
        )
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise SourceFetchError("invalid_source_url", "IP-literal source hosts are not allowed")
    resolver = dns_resolver or resolve_host_ips
    addresses = resolver(hostname)
    if not addresses:
        raise SourceFetchError("dns_resolution_failed", f"no addresses for host {hostname}")
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
        if (
            not ip.is_global
            or ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise SourceFetchError(
                "private_address_rejected",
                f"host {hostname} resolved to non-public address {address}",
            )
    return url


@dataclass(frozen=True)
class FetchedResponse:
    url: str
    status_code: int
    content_type: str
    content: bytes


class HttpsFetcher:
    """Allow-listed HTTPS fetcher with redirect, content-type and size controls."""

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        dns_resolver: Callable[[str], list[str]] | None = None,
        max_redirects: int = MAX_REDIRECTS,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_page_bytes: int = SNAPSHOT_MAX_PAGE_BYTES,
    ) -> None:
        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": USER_AGENT},
        )
        self._dns_resolver = dns_resolver
        self._max_redirects = max_redirects
        self._max_page_bytes = max_page_bytes

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch(self, url: str, *, max_bytes: int | None = None) -> FetchedResponse:
        limit = max_bytes or self._max_page_bytes
        if limit <= 0 or limit > self._max_page_bytes:
            raise SourceFetchError("invalid_limit", "page byte limit is invalid")
        current = url
        hops = 0
        while True:
            validate_source_url(current, dns_resolver=self._dns_resolver)
            try:
                with self._client.stream("GET", current) as response:
                    status = response.status_code
                    if status in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            raise SourceFetchError(
                                "invalid_redirect", "redirect response has no Location header"
                            )
                        hops += 1
                        if hops > self._max_redirects:
                            raise SourceFetchError(
                                "redirect_limit_exceeded", "too many redirects for source page"
                            )
                        next_url = urljoin(current, location)
                        validate_source_url(next_url, dns_resolver=self._dns_resolver)
                        current = next_url
                        continue
                    if status != 200:
                        raise SourceFetchError(
                            "upstream_http_error", f"source page returned HTTP {status}"
                        )
                    content_type = normalise_content_type(response.headers.get("content-type"))
                    if content_type not in ALLOWED_CONTENT_TYPES:
                        raise SourceFetchError(
                            "unsupported_content_type",
                            f"content type {content_type or 'missing'!r} is not allowed",
                        )
                    declared = response.headers.get("content-length")
                    if declared is not None:
                        try:
                            declared_bytes = int(declared)
                        except ValueError as exc:
                            raise SourceFetchError(
                                "invalid_content_length", "invalid Content-Length header"
                            ) from exc
                        if declared_bytes > limit:
                            raise SourceFetchError(
                                "page_too_large", "source page exceeds the approved per-page limit"
                            )
                    chunks: list[bytes] = []
                    total = 0
                    for chunk in response.iter_bytes():
                        total += len(chunk)
                        if total > limit:
                            raise SourceFetchError(
                                "page_too_large", "source page exceeds the approved per-page limit"
                            )
                        chunks.append(chunk)
                    return FetchedResponse(
                        url=current,
                        status_code=200,
                        content_type=content_type,
                        content=b"".join(chunks),
                    )
            except SourceFetchError:
                raise
            except httpx.HTTPError as exc:
                raise SourceFetchError(
                    "source_unreachable", f"source fetch failed: {type(exc).__name__}"
                ) from exc


def resolve_approved_spec(
    name: str,
    canonical_location: str,
    version_label: str,
    commit_sha: str | None,
) -> ApprovedSourceSpec:
    spec = APPROVED_REAL_SOURCES.get(name)
    if spec is None:
        raise SourceFetchError(
            "source_not_approved",
            f"source {name!r} is not one of the three approved active real sources",
        )
    if canonical_location.rstrip("/") != spec.canonical_location.rstrip("/"):
        raise SourceFetchError("pin_mismatch", "canonical location does not match the approved pin")
    if version_label != spec.version_label:
        raise SourceFetchError("pin_mismatch", "version label does not match the approved pin")
    if not commit_sha or commit_sha != spec.commit_sha:
        raise SourceFetchError("pin_mismatch", "commit SHA does not match the approved pin")
    return spec


def _clean_title(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned[:300] if cleaned else ""


def _title_from_html(content: bytes, fallback: str) -> str:
    try:
        from lxml import html as lxml_html

        tree = lxml_html.fromstring(content)
        titles = tree.xpath("//title/text()")
        if titles:
            title = _clean_title(str(titles[0]))
            title = re.sub(r"^PostgreSQL:\s*Documentation:\s*19:\s*", "", title)
            if title:
                return title
        headings = tree.xpath("//h1//text()")
        if headings:
            title = _clean_title(" ".join(str(item) for item in headings))
            if title:
                return title
    except Exception:
        pass
    return fallback


def _title_from_markdown(content: bytes, fallback: str) -> str:
    text = content.decode("utf-8", errors="replace")
    if text.startswith("---"):
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
        if match:
            front = match.group(1)
            title_match = re.search(r"^title:\s*(.+)$", front, re.M)
            if title_match:
                title = title_match.group(1).strip().strip("\"'")
                if title:
                    return _clean_title(title)
            text = text[match.end() :]
    heading = re.search(r"^#\s+(.+)$", text, re.M)
    if heading:
        title = re.sub(r"[`*_]", "", heading.group(1)).strip()
        if title:
            return _clean_title(title)
    return fallback


def _html_links(content: bytes, base_url: str) -> list[str]:
    try:
        from lxml import html as lxml_html

        tree = lxml_html.fromstring(content)
        hrefs = [str(href) for href in tree.xpath("//a/@href")]
    except Exception as exc:
        raise SourceFetchError("discovery_failed", "could not parse source index page") from exc
    links: list[str] = []
    for href in hrefs:
        absolute = urljoin(base_url, href.strip())
        if absolute not in links:
            links.append(absolute)
    return links


def _github_tree_items(fetcher: HttpsFetcher, repo: str, commit: str, path: str) -> list[dict]:
    url = f"https://github.com/{repo}/tree/{commit}/{path}"
    response = fetcher.fetch(url)
    text = response.content.decode("utf-8", errors="replace")
    for match in re.finditer(
        r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', text, re.S
    ):
        try:
            payload = json.loads(match.group(1))
        except Exception:
            continue
        items = _extract_tree_items(payload)
        if items is not None:
            return items
    raise SourceFetchError(
        "discovery_failed", f"could not extract GitHub tree listing for {repo}/{path}"
    )


def _extract_tree_items(payload: Any) -> list[dict] | None:
    if isinstance(payload, dict):
        route = payload.get("codeViewTreeRoute")
        if isinstance(route, dict):
            tree = route.get("tree")
            if isinstance(tree, dict) and isinstance(tree.get("items"), list):
                return [item for item in tree["items"] if isinstance(item, dict)]
        for value in payload.values():
            found = _extract_tree_items(value)
            if found is not None:
                return found
    elif isinstance(payload, list):
        for value in payload:
            found = _extract_tree_items(value)
            if found is not None:
                return found
    return None


def _discover_github_markdown(
    fetcher: HttpsFetcher,
    repo: str,
    commit: str,
    root: str,
    *,
    excluded_fragments: tuple[str, ...] = (),
) -> list[str]:
    queue: deque[str] = deque([root])
    seen = {root}
    files: set[str] = set()
    while queue:
        path = queue.popleft()
        if len(seen) > 500:
            raise SourceFetchError("discovery_limit_exceeded", "too many directories discovered")
        for item in _github_tree_items(fetcher, repo, commit, path):
            item_path = item.get("path")
            content_type = item.get("contentType")
            if not isinstance(item_path, str):
                continue
            if content_type == "directory":
                if item_path not in seen:
                    seen.add(item_path)
                    queue.append(item_path)
            elif content_type == "file":
                files.add(item_path)
        if len(files) > 5000:
            raise SourceFetchError("discovery_limit_exceeded", "too many files discovered")
    selected = []
    for item_path in sorted(files):
        if not item_path.endswith(".md"):
            continue
        if any(fragment in item_path for fragment in excluded_fragments):
            continue
        selected.append(item_path)
    return selected


def _fetch_raw_file(
    fetcher: HttpsFetcher,
    repo: str,
    commit: str,
    path: str,
    *,
    expected_digest: str | None = None,
) -> tuple[bytes, str]:
    url = f"https://raw.githubusercontent.com/{repo}/{commit}/{path}"
    response = fetcher.fetch(url)
    digest = sha256_hex(response.content)
    if expected_digest is not None and digest != expected_digest:
        raise SourceFetchError(
            "licence_integrity_mismatch",
            f"pinned licence artefact digest mismatch for {repo}/{path}",
        )
    return response.content, response.content_type


def _blob_url(repo: str, commit: str, path: str) -> str:
    return f"https://github.com/{repo}/blob/{commit}/{path}"


def _filename_from_path(path: str) -> str:
    return path.replace("/", "__")


def _doc_type_from_path(path: str) -> str:
    lowered = path.lower()
    if lowered.endswith(".markdown"):
        return "markdown"
    if lowered.endswith(".md"):
        return "md"
    if lowered.endswith(".html") or lowered.endswith(".htm"):
        return "html"
    if lowered.endswith(".txt"):
        return "txt"
    return "txt"


def _fetch_postgresql(fetcher: HttpsFetcher, spec: ApprovedSourceSpec) -> FetchedSource:
    base = spec.canonical_location
    index_url = urljoin(base, "index.html")
    index_response = fetcher.fetch(index_url)
    discovered: list[str] = []
    for link in _html_links(index_response.content, index_url):
        parsed = urlsplit(link)
        if parsed.scheme != "https" or parsed.hostname != "www.postgresql.org":
            continue
        if parsed.query or parsed.fragment:
            continue
        if not parsed.path.startswith("/docs/19/"):
            continue
        if not parsed.path.endswith(".html"):
            continue
        cleaned = f"https://www.postgresql.org{parsed.path}"
        if cleaned not in discovered:
            discovered.append(cleaned)
    legal_url = "https://www.postgresql.org/docs/19/legalnotice.html"
    if legal_url not in discovered:
        discovered.append(legal_url)
    discovered_sorted = sorted(discovered)
    selected = discovered_sorted[:SNAPSHOT_MAX_PAGES]
    truncated = len(discovered_sorted) > SNAPSHOT_MAX_PAGES
    pages: list[SourcePage] = []
    total_bytes = 0
    for url in selected:
        response = fetcher.fetch(url)
        total_bytes += len(response.content)
        if total_bytes > SNAPSHOT_MAX_TOTAL_BYTES:
            raise SourceFetchError(
                "snapshot_too_large", "source snapshot exceeds the approved total byte limit"
            )
        relative = urlsplit(url).path[len("/docs/19/") :]
        fallback = relative.rsplit("/", 1)[-1].rsplit(".", 1)[0].replace("_", " ")
        title = _title_from_html(response.content, fallback)
        pages.append(
            SourcePage(
                canonical_url=url,
                title=title,
                filename=_filename_from_path(relative),
                mime_type=response.content_type,
                content=response.content,
                digest=sha256_hex(response.content),
                doc_type=_doc_type_from_path(relative),
            )
        )
    copyright_content, copyright_type = _fetch_raw_file(
        fetcher,
        "postgres/postgres",
        spec.commit_sha,
        "COPYRIGHT",
        expected_digest=KNOWN_LICENCE_DIGESTS["PostgreSQL/COPYRIGHT"],
    )
    artefacts = (
        SourceArtefact(
            name="COPYRIGHT",
            canonical_url=_blob_url("postgres/postgres", spec.commit_sha, "COPYRIGHT"),
            mime_type=copyright_type,
            content=copyright_content,
            digest=sha256_hex(copyright_content),
        ),
    )
    return FetchedSource(
        pages=tuple(pages),
        artefacts=artefacts,
        discovered_page_count=len(discovered_sorted),
        selected_page_count=len(pages),
        truncated=truncated,
        notes={
            "scope": "PostgreSQL 19.0 documentation HTML under /docs/19/ (version-pinned)",
            "discovery": "links from https://www.postgresql.org/docs/19/index.html",
        },
    )


def _fetch_github_markdown_source(
    fetcher: HttpsFetcher,
    spec: ApprovedSourceSpec,
    *,
    repo: str,
    root: str,
    excluded_fragments: tuple[str, ...] = (),
    artefacts_spec: tuple[tuple[str, str, str | None], ...],
    scope_note: str,
) -> FetchedSource:
    discovered = _discover_github_markdown(
        fetcher,
        repo,
        spec.commit_sha,
        root,
        excluded_fragments=excluded_fragments,
    )
    selected = discovered[:SNAPSHOT_MAX_PAGES]
    truncated = len(discovered) > SNAPSHOT_MAX_PAGES
    pages: list[SourcePage] = []
    total_bytes = 0
    for path in selected:
        content, content_type = _fetch_raw_file(fetcher, repo, spec.commit_sha, path)
        total_bytes += len(content)
        if total_bytes > SNAPSHOT_MAX_TOTAL_BYTES:
            raise SourceFetchError(
                "snapshot_too_large", "source snapshot exceeds the approved total byte limit"
            )
        fallback = path.rsplit("/", 1)[-1].rsplit(".", 1)[0].replace("_", " ").replace("-", " ")
        title = _title_from_markdown(content, fallback)
        pages.append(
            SourcePage(
                canonical_url=_blob_url(repo, spec.commit_sha, path),
                title=title,
                filename=_filename_from_path(path),
                mime_type=content_type,
                content=content,
                digest=sha256_hex(content),
                doc_type=_doc_type_from_path(path),
            )
        )
    artefacts: list[SourceArtefact] = []
    for name, path, expected_digest in artefacts_spec:
        content, content_type = _fetch_raw_file(
            fetcher,
            repo,
            spec.commit_sha,
            path,
            expected_digest=expected_digest,
        )
        artefacts.append(
            SourceArtefact(
                name=name,
                canonical_url=_blob_url(repo, spec.commit_sha, path),
                mime_type=content_type,
                content=content,
                digest=sha256_hex(content),
            )
        )
    return FetchedSource(
        pages=tuple(pages),
        artefacts=tuple(artefacts),
        discovered_page_count=len(discovered),
        selected_page_count=len(pages),
        truncated=truncated,
        notes={
            "scope": scope_note,
            "discovery": (
                f"GitHub tree listing for {repo}/{root} at commit {spec.commit_sha}; "
                "content fetched from raw.githubusercontent.com at the same commit"
            ),
        },
    )


def fetch_real_source(
    *,
    name: str,
    canonical_location: str,
    version_label: str,
    commit_sha: str | None,
    fetcher: HttpsFetcher,
) -> FetchedSource:
    spec = resolve_approved_spec(name, canonical_location, version_label, commit_sha)
    if name == "PostgreSQL":
        result = _fetch_postgresql(fetcher, spec)
    elif name == "Prometheus":
        result = _fetch_github_markdown_source(
            fetcher,
            spec,
            repo="prometheus/docs",
            root="docs",
            artefacts_spec=(
                ("LICENSE", "LICENSE", KNOWN_LICENCE_DIGESTS["Prometheus/LICENSE"]),
                ("NOTICE", "NOTICE", None),
            ),
            scope_note="prometheus/docs local docs/ markdown content at pinned commit only",
        )
    elif name == "OpenTelemetry":
        result = _fetch_github_markdown_source(
            fetcher,
            spec,
            repo="open-telemetry/opentelemetry.io",
            root="content/en/docs",
            excluded_fragments=("/_includes/",),
            artefacts_spec=(
                (
                    "LICENSE",
                    "LICENSE",
                    KNOWN_LICENCE_DIGESTS["OpenTelemetry/LICENSE"],
                ),
            ),
            scope_note=(
                "opentelemetry.io content/en/docs markdown documentation at pinned commit "
                "(partials excluded; deterministic 200-page cap applied)"
            ),
        )
    else:  # pragma: no cover - guarded by resolve_approved_spec
        raise SourceFetchError("source_not_approved", f"source {name!r} is not approved")
    if not result.pages:
        raise SourceFetchError("empty_source", "approved source returned no documentation pages")
    if len(result.pages) > SNAPSHOT_MAX_PAGES:
        raise SourceFetchError("page_limit_exceeded", "snapshot exceeds the approved page limit")
    if sum(len(page.content) for page in result.pages) > SNAPSHOT_MAX_TOTAL_BYTES:
        raise SourceFetchError(
            "snapshot_too_large", "source snapshot exceeds the approved total byte limit"
        )
    return result
