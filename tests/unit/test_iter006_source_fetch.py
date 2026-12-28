"""Unit tests for the ITER-006 Step 2 approved real-source HTTPS connector."""

from __future__ import annotations

import hashlib
import json

import httpx
import pytest

from backend.services import source_fetch
from backend.services.source_fetch import (
    APPROVED_REAL_SOURCES,
    SNAPSHOT_MAX_PAGES,
    HttpsFetcher,
    SourceFetchError,
    fetch_real_source,
    resolve_approved_spec,
    validate_source_url,
)

PUBLIC_IP = "93.184.216.34"


def _resolver(_host: str) -> list[str]:
    return [PUBLIC_IP]


def _fetcher(handler) -> HttpsFetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    return HttpsFetcher(client=client, dns_resolver=_resolver)


def _response(
    content: bytes = b"ok",
    *,
    status: int = 200,
    content_type: str = "text/plain; charset=utf-8",
) -> httpx.Response:
    return httpx.Response(status, headers={"content-type": content_type}, content=content)


def _tree_html(items: list[dict]) -> bytes:
    payload = {
        "payload": {
            "codeViewTreeRoute": {
                "tree": {"items": items, "totalCount": len(items)},
            }
        }
    }
    return (
        '<html><body><script type="application/json">'
        + json.dumps(payload)
        + "</script></body></html>"
    ).encode()


def test_allowlist_and_ssrf_validation() -> None:
    valid = "https://www.postgresql.org/docs/19/index.html"
    assert validate_source_url(valid, dns_resolver=_resolver) == valid
    with pytest.raises(SourceFetchError) as insecure:
        validate_source_url("http://www.postgresql.org/docs/19/index.html", dns_resolver=_resolver)
    assert insecure.value.code == "insecure_source_url"
    with pytest.raises(SourceFetchError) as host:
        validate_source_url("https://example.com/page", dns_resolver=_resolver)
    assert host.value.code == "host_not_allowed"
    with pytest.raises(SourceFetchError) as userinfo:
        validate_source_url("https://user@github.com/page", dns_resolver=_resolver)
    assert userinfo.value.code == "invalid_source_url"
    with pytest.raises(SourceFetchError) as port:
        validate_source_url("https://github.com:8443/page", dns_resolver=_resolver)
    assert port.value.code == "invalid_source_url"
    with pytest.raises(SourceFetchError) as private:
        validate_source_url("https://github.com/page", dns_resolver=lambda _host: ["127.0.0.1"])
    assert private.value.code == "private_address_rejected"
    with pytest.raises(SourceFetchError) as metadata:
        validate_source_url(
            "https://github.com/page", dns_resolver=lambda _host: ["169.254.169.254"]
        )
    assert metadata.value.code == "private_address_rejected"


def test_fetcher_redirect_content_type_size_and_status_controls() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/redirect-off-list"):
            return httpx.Response(302, headers={"location": "https://evil.example/x"})
        if url.endswith("/redirect-on-list"):
            return httpx.Response(
                302, headers={"location": "https://raw.githubusercontent.com/ok.txt"}
            )
        if url.endswith("/ok.txt"):
            return _response(b"hello", content_type="text/plain; charset=utf-8")
        if url.endswith("/bad-type"):
            return _response(b"%PDF-1.4", content_type="application/pdf")
        if url.endswith("/too-large"):
            return _response(b"x" * (source_fetch.SNAPSHOT_MAX_PAGE_BYTES + 1))
        if url.endswith("/missing"):
            return _response(b"not found", status=404, content_type="text/plain")
        return _response(b"unexpected", status=500, content_type="text/plain")

    fetcher = _fetcher(handler)
    try:
        redirected = fetcher.fetch("https://github.com/redirect-on-list")
        assert redirected.url == "https://raw.githubusercontent.com/ok.txt"
        assert redirected.content == b"hello"
        with pytest.raises(SourceFetchError) as off_list:
            fetcher.fetch("https://github.com/redirect-off-list")
        assert off_list.value.code == "host_not_allowed"
        with pytest.raises(SourceFetchError) as content_type:
            fetcher.fetch("https://github.com/bad-type")
        assert content_type.value.code == "unsupported_content_type"
        with pytest.raises(SourceFetchError) as too_large:
            fetcher.fetch("https://github.com/too-large")
        assert too_large.value.code == "page_too_large"
        with pytest.raises(SourceFetchError) as http_error:
            fetcher.fetch("https://github.com/missing")
        assert http_error.value.code == "upstream_http_error"
    finally:
        fetcher.close()


def test_approved_pin_resolution_rejects_unapproved_or_moving_references() -> None:
    sql = APPROVED_REAL_SOURCES["PostgreSQL"]
    resolved = resolve_approved_spec(
        "PostgreSQL", sql.canonical_location, sql.version_label, sql.commit_sha
    )
    assert resolved.commit_sha == "5c839a2a08b9b87a349be97371fac6c5a2873b10"
    with pytest.raises(SourceFetchError) as wrong_commit:
        resolve_approved_spec("PostgreSQL", sql.canonical_location, "19.0", "main")
    assert wrong_commit.value.code == "pin_mismatch"
    with pytest.raises(SourceFetchError) as deferred:
        resolve_approved_spec("FastAPI", "https://fastapi.tiangolo.com/", "0.169.1", "abc")
    assert deferred.value.code == "source_not_approved"
    with pytest.raises(SourceFetchError) as location:
        resolve_approved_spec(
            "PostgreSQL",
            "https://www.postgresql.org/docs/current/",
            sql.version_label,
            sql.commit_sha,
        )
    assert location.value.code == "pin_mismatch"


def test_postgresql_connector_page_cap_manifest_artefacts_and_limits(monkeypatch) -> None:
    copyright_bytes = b"PostgreSQL copyright notice"
    monkeypatch.setitem(
        source_fetch.KNOWN_LICENCE_DIGESTS,
        "PostgreSQL/COPYRIGHT",
        hashlib.sha256(copyright_bytes).hexdigest(),
    )
    links = "".join(f'<a href="p{index:03d}.html">page</a>' for index in range(205))

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/docs/19/index.html"):
            return _response(
                f"<html><body>{links}</body></html>".encode(),
                content_type="text/html; charset=utf-8",
            )
        if url.endswith("/COPYRIGHT"):
            return _response(copyright_bytes, content_type="text/plain")
        if "/docs/19/" in url:
            title = url.rsplit("/", 1)[-1].replace(".html", "")
            return _response(
                f"<html><head><title>PostgreSQL: Documentation: 19: {title}</title></head>"
                "<body><h1>Doc</h1></body></html>".encode(),
                content_type="text/html; charset=utf-8",
            )
        return _response(b"missing", status=404, content_type="text/plain")

    fetcher = _fetcher(handler)
    try:
        fetched = fetch_real_source(
            name="PostgreSQL",
            canonical_location="https://www.postgresql.org/docs/19/",
            version_label="19.0",
            commit_sha="5c839a2a08b9b87a349be97371fac6c5a2873b10",
            fetcher=fetcher,
        )
    finally:
        fetcher.close()
    assert fetched.discovered_page_count == 206
    assert fetched.selected_page_count == SNAPSHOT_MAX_PAGES
    assert fetched.truncated is True
    assert len(fetched.pages) == SNAPSHOT_MAX_PAGES
    assert fetched.pages[0].title
    assert any(page.canonical_url.endswith("/legalnotice.html") for page in fetched.pages)
    assert fetched.artefacts[0].name == "COPYRIGHT"
    assert fetched.artefacts[0].digest == hashlib.sha256(copyright_bytes).hexdigest()


def test_postgresql_connector_rejects_wrong_content_type_and_total_size(monkeypatch) -> None:
    copyright_bytes = b"PostgreSQL copyright notice"
    monkeypatch.setitem(
        source_fetch.KNOWN_LICENCE_DIGESTS,
        "PostgreSQL/COPYRIGHT",
        hashlib.sha256(copyright_bytes).hexdigest(),
    )

    def wrong_type(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/index.html"):
            return _response(b'<a href="p001.html">p</a>', content_type="text/html; charset=utf-8")
        if str(request.url).endswith("/COPYRIGHT"):
            return _response(copyright_bytes, content_type="text/plain")
        return _response(b"%PDF-1.4", content_type="application/pdf")

    fetcher = _fetcher(wrong_type)
    try:
        with pytest.raises(SourceFetchError) as exc:
            fetch_real_source(
                name="PostgreSQL",
                canonical_location="https://www.postgresql.org/docs/19/",
                version_label="19.0",
                commit_sha="5c839a2a08b9b87a349be97371fac6c5a2873b10",
                fetcher=fetcher,
            )
        assert exc.value.code == "unsupported_content_type"
    finally:
        fetcher.close()

    big_links = "".join(f'<a href="p{index:03d}.html">page</a>' for index in range(180))

    def too_big(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/index.html"):
            return _response(
                f"<html><body>{big_links}</body></html>".encode(),
                content_type="text/html; charset=utf-8",
            )
        if str(request.url).endswith("/COPYRIGHT"):
            return _response(copyright_bytes, content_type="text/plain")
        return _response(b"x" * 30_000, content_type="text/html; charset=utf-8")

    fetcher = _fetcher(too_big)
    try:
        with pytest.raises(SourceFetchError) as exc:
            fetch_real_source(
                name="PostgreSQL",
                canonical_location="https://www.postgresql.org/docs/19/",
                version_label="19.0",
                commit_sha="5c839a2a08b9b87a349be97371fac6c5a2873b10",
                fetcher=fetcher,
            )
        assert exc.value.code == "snapshot_too_large"
    finally:
        fetcher.close()


def test_prometheus_connector_docs_scope_and_artefacts(monkeypatch) -> None:
    license_bytes = b"Apache-2.0"
    monkeypatch.setitem(
        source_fetch.KNOWN_LICENCE_DIGESTS,
        "Prometheus/LICENSE",
        hashlib.sha256(license_bytes).hexdigest(),
    )
    commit = "2397028e2a89442aa38efd02d61b3c7cdff32b96"

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == f"https://github.com/prometheus/docs/tree/{commit}/docs":
            return _response(
                _tree_html(
                    [
                        {"path": "docs/guides", "contentType": "directory", "name": "guides"},
                        {"path": "docs/index.md", "contentType": "file", "name": "index.md"},
                    ]
                ),
                content_type="text/html; charset=utf-8",
            )
        if url == f"https://github.com/prometheus/docs/tree/{commit}/docs/guides":
            return _response(
                _tree_html([{"path": "docs/guides/a.md", "contentType": "file"}]),
                content_type="text/html; charset=utf-8",
            )
        if url.endswith("/LICENSE"):
            return _response(license_bytes, content_type="text/plain; charset=utf-8")
        if url.endswith("/NOTICE"):
            return _response(b"NOTICE text", content_type="text/plain; charset=utf-8")
        if url.endswith(".md"):
            return _response(
                b"---\ntitle: Guide Page\n---\n# Heading\nBody text\n",
                content_type="text/plain; charset=utf-8",
            )
        return _response(b"missing", status=404, content_type="text/plain")

    fetcher = _fetcher(handler)
    try:
        fetched = fetch_real_source(
            name="Prometheus",
            canonical_location="https://github.com/prometheus/docs",
            version_label="commit-2397028e2a89",
            commit_sha=commit,
            fetcher=fetcher,
        )
    finally:
        fetcher.close()
    assert fetched.selected_page_count == 2
    assert fetched.truncated is False
    assert {artefact.name for artefact in fetched.artefacts} == {"LICENSE", "NOTICE"}
    assert all(
        page.canonical_url.startswith(f"https://github.com/prometheus/docs/blob/{commit}/")
        for page in fetched.pages
    )
    assert fetched.pages[0].title == "Guide Page"


def test_opentelemetry_connector_excludes_partials_and_caps_pages(monkeypatch) -> None:
    license_bytes = b"CC-BY-4.0"
    monkeypatch.setitem(
        source_fetch.KNOWN_LICENCE_DIGESTS,
        "OpenTelemetry/LICENSE",
        hashlib.sha256(license_bytes).hexdigest(),
    )
    commit = "f1a074a1d8dc390c2abcac98ad671f38d0c73d88"
    items = [
        {"path": "content/en/docs/_includes", "contentType": "directory"},
        *[
            {"path": f"content/en/docs/p{index:03d}.md", "contentType": "file"}
            for index in range(205)
        ],
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith(f"/tree/{commit}/content/en/docs"):
            return _response(_tree_html(items), content_type="text/html; charset=utf-8")
        if url.endswith(f"/tree/{commit}/content/en/docs/_includes"):
            return _response(
                _tree_html(
                    [{"path": "content/en/docs/_includes/partial.md", "contentType": "file"}]
                ),
                content_type="text/html; charset=utf-8",
            )
        if url.endswith("/LICENSE"):
            return _response(license_bytes, content_type="text/plain; charset=utf-8")
        if url.endswith(".md"):
            return _response(
                b"---\ntitle: OTel Page\n---\n# Heading\nTelemetry docs.\n",
                content_type="text/plain; charset=utf-8",
            )
        return _response(b"missing", status=404, content_type="text/plain")

    fetcher = _fetcher(handler)
    try:
        fetched = fetch_real_source(
            name="OpenTelemetry",
            canonical_location="https://github.com/open-telemetry/opentelemetry.io",
            version_label="2026.09",
            commit_sha=commit,
            fetcher=fetcher,
        )
    finally:
        fetcher.close()
    assert fetched.discovered_page_count == 205
    assert fetched.selected_page_count == SNAPSHOT_MAX_PAGES
    assert fetched.truncated is True
    assert all("_includes" not in page.canonical_url for page in fetched.pages)
    assert fetched.artefacts[0].name == "LICENSE"
