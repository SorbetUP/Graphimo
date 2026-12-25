import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import pytest

ROOT = Path(__file__).parents[1]
sync_api = pytest.importorskip("playwright.sync_api")


def _start(folder, port):
    proc = subprocess.Popen(
        [sys.executable, "-m", "graphimo_core", str(folder), "--port", str(port), "--no-browser", "--no-addons"],
        cwd=ROOT, env=dict(os.environ, HOME=str(folder.parent)),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(200):
        try:
            urlopen(f"http://127.0.0.1:{port}/api/bootstrap", timeout=1)
            return proc
        except OSError:
            time.sleep(.1)
    proc.kill()
    raise AssertionError("server did not start")


def test_open_page_reloads_after_server_restart(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    folder = tmp_path / "ws"
    folder.mkdir()
    proc = _start(folder, port)
    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{port}/")
            sync_api.expect(page.locator("#more-btn")).to_be_visible()
            page.wait_for_timeout(1500)
            page.evaluate("window.beforeRestart = true")
            with page.expect_event("load", timeout=20000):
                proc.terminate()
                proc.wait(timeout=10)
                proc = _start(folder, port)
            assert page.evaluate("window.beforeRestart") is None
            sync_api.expect(page.locator("#more-btn")).to_be_visible()
            page.wait_for_timeout(2500)
            sync_api.expect(page.get_by_text("Unauthorized")).to_have_count(0)
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
