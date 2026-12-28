"""Playwright + axe-core WCAG 2.2 AA accessibility baseline across all UI views."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
MOCK_API = Path.home() / ".hermes" / "cache" / "scratch" / "rag_ui_smoke_api.py"

VIEWS: dict[str, str] = {
    "Overview": "Overview",
    "Knowledge Bases": "Knowledge Bases",
    "Documents & Upload": "Documents & Upload",
    "Document detail": "Document detail",
    "Ask & Answer": "Ask & Answer",
    "Suggestions": "Suggestions",
    "Sources": "Sources",
    "Evaluations": "Evaluations",
    "Quality review": "Quality review",
    "Approvals": "Approvals",
    "Audit": "Audit",
    "Alerts": "Alerts",
    "Incidents": "Incidents & evidence",
    "Detection": "Detection rules & baselines",
    "Operations": "Operations",
    "Config & Governance": "Config & Governance",
    "Releases & Rollbacks": "Releases & Rollbacks",
}
WCAG_22_AA_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
KNOWN_SERIOUS_CONTRAST = (
    # Streamlit sidebar session timer caption (3.81:1).
    "foreground color: #7f7e7d, background color: #f8f8f7",
    # Streamlit st.caption helper text (3.88:1).
    "foreground color: #828180, background color: #ffffff",
    # Streamlit st.json syntax token in Audit redacted export (3.87:1).
    "foreground color: #dc322f, background color: #ebebeb",
)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_http(url: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=1).read()
            return
        except Exception:
            time.sleep(0.5)
    raise AssertionError(f"server did not start: {url}")


@pytest.mark.skipif(not MOCK_API.exists(), reason="local read-only mock API fixture unavailable")
def test_all_views_wcag22aa_accessibility_baseline(tmp_path: Path) -> None:
    api_port = _free_port()
    ui_port = _free_port()
    mock_source = MOCK_API.read_text()
    mock_source = mock_source.replace(
        '        elif path == "/api/v1/alerts":',
        '        elif path == "/api/v1/releases":\n'
        '            self._send({"items": []})\n'
        '        elif path == "/api/v1/retention-policies":\n'
        '            self._send({"items": []})\n'
        '        elif path == "/api/v1/alerts":',
        1,
    )
    mock_file = tmp_path / "mock_api.py"
    mock_file.write_text(mock_source)
    api = subprocess.Popen(
        [sys.executable, str(mock_file), str(api_port)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    env = {
        **os.environ,
        "RAG_API_URL": f"http://127.0.0.1:{api_port}",
        "RAG_UI_ACCESS_TOKEN": "dev-smoke-token",
        "STREAMLIT_BROWSER_GATHER_USAGE_STATS": "false",
    }
    ui = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            "frontend/streamlit_app/app.py",
            "--server.port",
            str(ui_port),
            "--server.headless",
            "true",
            "--server.address",
            "127.0.0.1",
        ],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    checked: dict[str, int] = {}
    unexpected: list[dict[str, object]] = []
    try:
        _wait_http(f"http://127.0.0.1:{api_port}/health")
        _wait_http(f"http://127.0.0.1:{ui_port}/_stcore/health")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{ui_port}", wait_until="networkidle")
            page.get_by_role("radio", name="Overview").first.wait_for(timeout=20000)
            axe = Axe()
            for view, heading in VIEWS.items():
                page.get_by_text(view, exact=True).first.click()
                page.get_by_role("heading", name=heading, exact=True).wait_for(timeout=20000)
                result = axe.run(
                    page,
                    options={
                        "runOnly": {"type": "tag", "values": WCAG_22_AA_TAGS},
                        "resultTypes": ["violations"],
                    },
                )
                violations = result.response["violations"]
                baseline_nodes = 0
                for violation in violations:
                    rule_id = str(violation.get("id"))
                    impact = violation.get("impact")
                    for node in violation.get("nodes", []):
                        summary = str(node.get("failureSummary", ""))
                        is_known = rule_id == "color-contrast" and any(
                            marker in summary for marker in KNOWN_SERIOUS_CONTRAST
                        )
                        if is_known:
                            baseline_nodes += 1
                        elif impact in ("critical", "serious"):
                            unexpected.append(
                                {
                                    "view": view,
                                    "rule": rule_id,
                                    "impact": impact,
                                    "html": str(node.get("html", ""))[:200],
                                    "target": node.get("target"),
                                    "summary": summary,
                                }
                            )
                checked[view] = baseline_nodes
            browser.close()
        assert ui.poll() is None
    finally:
        for proc in (ui, api):
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

    assert set(checked) == set(VIEWS)
    # Every view renders the shared sidebar session-timer caption; fail if the
    # baseline collection silently stopped seeing it.
    for view, count in checked.items():
        assert count >= 1, f"known baseline issue not observed on view {view!r}"
    assert not unexpected, f"WCAG 2.2 AA serious/critical axe regressions: {unexpected}"
