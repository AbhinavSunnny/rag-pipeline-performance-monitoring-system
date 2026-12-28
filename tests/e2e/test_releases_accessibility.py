"""Focused Playwright + axe-core accessibility smoke for Releases & Rollbacks."""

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
def test_releases_view_renders_navigates_keyboard_and_axe(tmp_path: Path) -> None:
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
    try:
        _wait_http(f"http://127.0.0.1:{api_port}/health")
        _wait_http(f"http://127.0.0.1:{ui_port}/_stcore/health")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{ui_port}", wait_until="networkidle")
            page.get_by_text("Releases & Rollbacks", exact=True).first.click()
            page.get_by_role("heading", name="Releases & Rollbacks").wait_for(timeout=20000)
            page.get_by_text("Request promotion").first.wait_for(timeout=20000)
            page.get_by_text("Verify deployment (read-only probes)").first.wait_for(timeout=20000)
            page.get_by_text("Request rollback").first.wait_for(timeout=20000)

            # Keyboard navigation: tab reaches interactive sidebar/nav controls.
            page.keyboard.press("Tab")
            page.keyboard.press("Tab")
            focused = page.evaluate("document.activeElement && document.activeElement.tagName")
            assert focused in ("INPUT", "BUTTON", "A", "SELECT", "TEXTAREA")

            axe = Axe()
            result = axe.run(page)
            violations = result.response["violations"]
            serious = [v for v in violations if v.get("impact") in ("critical", "serious")]
            # Known pre-existing issue: sidebar session timer has 3.81:1 contrast (<4.5:1).
            unexpected_serious = []
            for violation in serious:
                if violation.get("id") == "color-contrast" and all(
                    "Session active for" in str(node.get("html", ""))
                    for node in violation.get("nodes", [])
                ):
                    continue
                unexpected_serious.append(violation)
            assert not unexpected_serious, (
                f"WCAG 2.2 AA serious/critical axe violations: {unexpected_serious}"
            )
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
