from __future__ import annotations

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

from graphimo_core.project import Project
from test_group_selection import SOURCE


ROOT = Path(__file__).parents[1]


def test_canvas_marquee_creates_group_and_explains_nested_scope(tmp_path):
    project_file = tmp_path / "pipeline.py"
    project_file.write_text(SOURCE, encoding="utf-8")
    project = Project(project_file)
    try:
        for ident, x in (
            ("a1111111", 0),
            ("b2222222", 500),
            ("c3333333", 1000),
            ("d4444444", 1500),
        ):
            project.set_layout(ident, x, 120)
    finally:
        project.close()

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "graphimo_core", str(project_file), "--port", str(port), "--no-browser"],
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
            pytest.fail("Graphimo server did not start")

        with sync_playwright() as playwright:
            binary = os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
            browser = playwright.chromium.launch(
                executable_path=binary,
                headless=True,
                args=["--no-sandbox"] if binary else [],
            )
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                try:
                    page.goto(url)
                except PlaywrightError as exc:
                    if "ERR_BLOCKED_BY_ADMINISTRATOR" in str(exc):
                        pytest.skip("Browser environment policy blocks localhost navigation")
                    raise

                first = page.locator("#node-b2222222")
                second = page.locator("#node-c3333333")
                expect(first).to_be_visible()
                expect(second).to_be_visible()
                a, b = first.bounding_box(), second.bounding_box()
                assert a and b
                start = (min(a["x"], b["x"]) - 12, min(a["y"], b["y"]) - 12)
                end = (max(a["x"] + a["width"], b["x"] + b["width"]) + 12,
                       max(a["y"] + a["height"], b["y"] + b["height"]) + 12)
                page.mouse.move(*start)
                page.mouse.down()
                page.mouse.move(*end, steps=8)
                page.mouse.up()

                expect(first).to_have_class("node selected")
                expect(second).to_have_class("node selected")
                first.locator(".node-header").click(button="right")
                expect(page.locator("#more-menu")).to_be_hidden()
                group_action = page.get_by_role("button", name="Create Group Block", exact=True)
                expect(group_action).to_be_enabled()
                group_action.click()
                # The name is asked inside the app now, not by a browser prompt.
                expect(page.locator("#ask-dialog")).to_be_visible()
                page.fill("#ask-input", "transform_pair")
                page.locator("#ask-confirm").click()
                expect(page.locator("#nodes")).to_contain_text("transform_pair", timeout=15000)

                group_files = [path for path in (tmp_path / "groups").glob("*.py") if path.name != "__init__.py"]
                assert len(group_files) == 1
                group_source = group_files[0].read_text(encoding="utf-8")
                assert "# graphimo:group" in group_source
                assert "def transform_pair" in group_source
                assert "add_one(value=value)" in group_source
                assert "double(value=g_add)" in group_source
                compile(project_file.read_text(encoding="utf-8"), str(project_file), "exec")
                compile(group_source, str(group_files[0]), "exec")

                group_card = page.locator("#nodes .node").filter(has_text="transform_pair").first
                group_card.click()
                page.keyboard.press("Enter")
                expect(page.locator("#scope-back")).to_be_visible()
                group_port = page.locator("#nodes .port-name[title='value']").first
                expect(group_port).to_have_attribute("aria-label", "Input value")
                page.locator("#more-btn").click()
                page.locator("#artifacts-action").click()
                expect(page.locator("#library")).to_be_visible(timeout=3000)
                expect(page.locator("#components")).to_contain_text("Run snapshots")
                page.locator("#collapse-library").click()
                page.locator("#scope-back").click()
                expect(page.locator("#scope-back")).to_be_hidden()

                group_card = page.locator("#nodes .node").filter(has_text="transform_pair").first
                group_card.click()
                group_card.hover()
                open_group = group_card.get_by_role("button", name="Open group", exact=True)
                open_group.focus()
                open_group.press("Enter")
                group_port = page.locator("#nodes .port-name[title='value']").first
                expect(group_port).to_have_attribute("aria-label", "Input value")
                page.locator(".node-header").first.click(button="right")
                expect(page.locator("#context-menu")).to_be_visible()
                expect(page.locator("#group-selection")).to_be_hidden()
            finally:
                browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def test_a_block_dropped_on_group_outputs_keeps_its_values(tmp_path):
    """Dropping a block on the outputs card publishes what it produces.

    Hand-wiring the block to `Group outputs` was the only way to add a value
    before: the card had to be reached with a wire, one port per connection.
    """
    project_file = tmp_path / "pipeline.py"
    project_file.write_text(SOURCE, encoding="utf-8")
    project = Project(project_file)
    try:
        for ident, x in (("b2222222", 0), ("c3333333", 500)):
            project.set_layout(ident, x, 120)
    finally:
        project.close()

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "graphimo_core", str(project_file), "--port", str(port), "--no-browser"],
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
            pytest.fail("Graphimo server did not start")

        with sync_playwright() as playwright:
            binary = os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
            browser = playwright.chromium.launch(
                executable_path=binary,
                headless=True,
                args=["--no-sandbox"] if binary else [],
            )
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                try:
                    page.goto(url)
                except PlaywrightError as exc:
                    if "ERR_BLOCKED_BY_ADMINISTRATOR" in str(exc):
                        pytest.skip("Browser environment policy blocks localhost navigation")
                    raise
                first = page.locator("#node-b2222222")
                second = page.locator("#node-c3333333")
                expect(first).to_be_visible()
                first.click()
                second.click(modifiers=["Shift"])
                second.locator(".node-header").click(button="right")
                page.get_by_role("button", name="Create Group Block", exact=True).click()
                page.fill("#ask-input", "pair")
                page.locator("#ask-confirm").click()
                card = page.locator("#nodes .node").filter(has_text="pair").first
                expect(card).to_be_visible(timeout=15000)
                card.click()
                page.keyboard.press("Enter")

                outputs = page.locator("#node-group_outputs")
                expect(outputs).to_be_visible(timeout=15000)
                expect(outputs).to_contain_text("Drop a block here to keep its outputs")
                before = outputs.locator(".port-name").count()

                header = page.locator("#node-b2222222 .node-header").bounding_box()
                target = outputs.bounding_box()
                assert header and target
                page.mouse.move(header["x"] + 40, header["y"] + 10)
                page.mouse.down()
                page.mouse.move(header["x"] + 60, header["y"] + 14, steps=3)
                page.mouse.move(target["x"] + target["width"] / 2,
                                target["y"] + target["height"] / 2, steps=12)
                assert "drop-active" in (outputs.get_attribute("class") or "")
                page.mouse.up()

                expect(outputs.locator(".port-name")).to_have_count(before + 1, timeout=15000)
                group_files = [path for path in (tmp_path / "groups").glob("*.py") if path.name != "__init__.py"]
                assert len(group_files) == 1
                group_source = group_files[0].read_text(encoding="utf-8")
                lines = group_source.splitlines()
                returned = lines[lines.index("    # graphimo:end") + 1]
                assert returned.startswith("    return (")
                compile(project_file.read_text(encoding="utf-8"), str(project_file), "exec")
                compile(group_source, str(group_files[0]), "exec")
                first.locator('.node-header').click()
                second.locator('.node-header').click(modifiers=['Shift'])
                second.locator('.node-header').click(button='right')
                page.locator('#context-outputs').click(timeout=3000)
                page.locator('#save-view').click()
                page.locator('#ask-input').fill('Pair')
                page.locator('#ask-confirm').click()
                expect(page.locator('#result-title')).to_have_text('Pair')
                page.keyboard.press('Escape')
                page.locator('#more-btn').click()
                page.locator('#saved-views').click()
                page.get_by_role('button', name='Pair · 2/2').click(timeout=3000)
                expect(page.locator('.selected-output')).to_have_count(2)
            finally:
                browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
