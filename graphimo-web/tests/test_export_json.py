"""Browser test for exporting the current graph as JSON from the More menu."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

ROOT = Path(__file__).parents[1]


def test_export_graph_json_from_more_menu(tmp_path):
    notebook = tmp_path / "sample_pipeline.py"
    shutil.copy(ROOT / "examples" / "demo.py", notebook)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    proc = subprocess.Popen(
        [sys.executable, "-m", "graphimo_core", str(notebook), "--port", str(port), "--no-browser"],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("Server did not start")

        with sync_playwright() as pw:
            binary = os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
            browser = pw.chromium.launch(
                executable_path=binary,
                headless=True,
                args=["--no-sandbox"] if binary else [],
            )
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on(
                "console",
                lambda msg: errors.append(f"console {msg.type}: {msg.text}")
                if msg.type == "error"
                else None,
            )
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if "ERR_BLOCKED_BY_ADMINISTRATOR" in str(exc):
                    pytest.skip("Browser environment policy blocks localhost navigation; run on desktop.")
                raise

            expect(page.locator(".node")).to_have_count(4)

            page.locator("#more-btn").click()
            expect(page.locator("#more-menu")).to_be_visible()

            with page.expect_download() as download_info:
                page.locator("#settings").click()
                page.locator("#export-graph-json").click()

            expect(page.locator("#more-menu")).to_be_hidden()
            download = download_info.value
            assert download.suggested_filename == "sample_pipeline-graph.json"

            payload = json.loads(Path(download.path()).read_text(encoding="utf-8"))
            assert payload["name"] == "sample_pipeline.py"
            assert payload["scope"] is None
            assert isinstance(payload["instances"], list)
            assert len(payload["instances"]) == 4

            expected_keys = {"id", "function", "variable", "bindings", "position", "size", "status"}
            for instance in payload["instances"]:
                assert expected_keys <= set(instance.keys())
                assert isinstance(instance["position"], dict)
                assert isinstance(instance["position"]["x"], (int, float))
                assert isinstance(instance["position"]["y"], (int, float))
                assert isinstance(instance["size"], dict)
                assert isinstance(instance["size"]["width"], (int, float))
                assert isinstance(instance["size"]["height"], (int, float))

            assert isinstance(payload["edges"], list)
            assert len(payload["edges"]) >= 1
            for edge in payload["edges"]:
                assert {"source", "target", "input"} <= set(edge.keys())

            assert errors == []
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
