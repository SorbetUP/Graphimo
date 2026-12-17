"""Playwright browser tests for the canvas mini-map and grid snapping."""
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


def _no_overlap(a, b):
    return (
        a['right'] <= b['left'] + 0.5
        or a['left'] >= b['right'] - 0.5
        or a['bottom'] <= b['top'] + 0.5
        or a['top'] >= b['bottom'] - 0.5
    )


def test_minimap_and_grid_snap(tmp_path):
    project_file = tmp_path / 'demo.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', project_file)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]

    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(project_file), '--port', str(port), '--no-browser'],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail('Server did not start')

        with sync_playwright() as pw:
            binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser = pw.chromium.launch(
                executable_path=binary,
                headless=True,
                args=['--no-sandbox'] if binary else [],
            )
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on(
                'console',
                lambda msg: errors.append(f'console {msg.type}: {msg.text}') if msg.type == 'error' else None,
            )
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks localhost navigation; run on desktop.')
                raise

            expect(page.locator('.node')).to_have_count(4)
            minimap = page.locator('#minimap')
            toggle = page.locator('.history-pill #map-toggle')
            toggle.click()
            expect(minimap).to_be_hidden()
            page.reload()
            expect(page.locator('.node')).to_have_count(4)
            expect(minimap).to_be_hidden()
            expect(toggle).to_have_attribute('aria-pressed', 'false')
            toggle.click()
            expect(toggle).to_have_attribute('aria-pressed', 'true')
            expect(minimap).to_be_visible()
            expect(page.locator('#minimap .minimap-node')).to_have_count(4)
            expect(page.locator('#minimap .minimap-viewport')).to_have_count(1)

            # Check no overlap with #logs-btn or .dock when drawer is closed.
            rects = page.evaluate("""() => ({
                minimap: document.querySelector('#minimap').getBoundingClientRect(),
                logs: document.querySelector('#logs-btn').getBoundingClientRect(),
                dock: document.querySelector('.dock').getBoundingClientRect(),
            })""")
            assert _no_overlap(rects['minimap'], rects['logs']), rects
            assert _no_overlap(rects['minimap'], rects['dock']), rects

            # Open Terminal drawer and verify #minimap shifts left and does not overlap .drawer, #logs-btn, or .dock.
            page.locator('#logs-btn').click()
            expect(page.locator('#terminal')).to_be_visible()
            rects_drawer = page.evaluate("""() => ({
                minimap: document.querySelector('#minimap').getBoundingClientRect(),
                logsBtn: document.querySelector('#logs-btn').getBoundingClientRect(),
                dock: document.querySelector('.dock').getBoundingClientRect(),
                drawer: document.querySelector('#terminal').getBoundingClientRect(),
            })""")
            assert _no_overlap(rects_drawer['minimap'], rects_drawer['logsBtn']), rects_drawer
            assert _no_overlap(rects_drawer['minimap'], rects_drawer['dock']), rects_drawer
            assert _no_overlap(rects_drawer['minimap'], rects_drawer['drawer']), rects_drawer
            page.locator('#close-term').click()
            expect(page.locator('#terminal')).to_be_hidden()

            # A single gesture moving several automatic positions is one undo step.
            def positions():
                return page.locator('.node').evaluate_all(
                    'nodes => nodes.map(n => [n.style.left, n.style.top])'
                )
            before = positions()
            wire = page.locator('#edges .wire').first.element_handle()
            page.keyboard.press("Control+a")
            expect(page.locator('#edges .wire > path.highlight')).to_have_count(6)
            expect(page.locator('#minimap .minimap-node.selected')).to_have_count(4)
            assert wire.evaluate("el => el.isConnected && !!el.querySelector('.wire-hit')")
            header = page.locator("#node-1a2b3c4d .node-header").bounding_box()
            x, y = header["x"] + 45, header["y"] + 12
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + 75, y + 60, steps=6)
            page.mouse.up()
            expect(page.locator("#undo")).to_be_enabled()
            moved = positions()
            assert all(a != b for a, b in zip(before, moved))
            page.locator("#undo").click()
            expect(page.locator("#redo")).to_be_enabled()
            assert positions() == before
            page.locator("#redo").click()
            expect(page.locator("#redo")).to_be_disabled()
            assert positions() == moved
            page.reload()
            expect(page.locator('.node')).to_have_count(4)
            assert positions() == moved
            page.keyboard.press("Escape")

            # Clicking #minimap pans the canvas.
            transform_before = page.locator('#world').evaluate('(el) => el.style.transform')
            box = minimap.bounding_box()
            assert box is not None
            page.mouse.click(box['x'] + box['width'] * 0.2, box['y'] + box['height'] * 0.2)
            transform_after = page.locator('#world').evaluate('(el) => el.style.transform')
            assert transform_after != transform_before

            # Dragging a node with grid enabled snaps its coordinates to 30px grid step.
            node_header = page.locator('#node-1a2b3c4d .node-header')
            hdr_box = node_header.bounding_box()
            assert hdr_box is not None
            start_x = hdr_box['x'] + hdr_box['width'] / 2
            start_y = hdr_box['y'] + hdr_box['height'] / 2
            page.mouse.move(start_x, start_y)
            page.mouse.down()
            page.mouse.move(start_x + 43, start_y + 37, steps=5)
            page.mouse.up()

            pos_snapped = page.locator('#node-1a2b3c4d').evaluate(
                '(el) => ({ x: parseFloat(el.style.left), y: parseFloat(el.style.top) })'
            )
            assert pos_snapped['x'] % 30 == 0, pos_snapped
            assert pos_snapped['y'] % 30 == 0, pos_snapped

            # Disable grid and verify dragging by a non-multiple offset does not snap to 30px.
            page.locator('#more-btn').click()
            page.locator('#settings').click()
            page.locator('#pref-grid').uncheck()
            page.locator('#close-settings').click()
            hdr_box2 = node_header.bounding_box()
            assert hdr_box2 is not None
            sx2 = hdr_box2['x'] + hdr_box2['width'] / 2
            sy2 = hdr_box2['y'] + hdr_box2['height'] / 2
            page.mouse.move(sx2, sy2)
            page.mouse.down()
            page.mouse.move(sx2 + 17, sy2 + 13, steps=5)
            page.mouse.up()
            pos_free = page.locator('#node-1a2b3c4d').evaluate(
                '(el) => ({ x: parseFloat(el.style.left), y: parseFloat(el.style.top) })'
            )
            assert (pos_free['x'] % 30 != 0) or (pos_free['y'] % 30 != 0), pos_free

            page.locator('#logs-btn').click()
            for width in (747, 651):
                page.set_viewport_size({'width': width, 'height': 822})
                expect(page.locator('#terminal')).to_be_visible()
                bars = [page.locator(selector).evaluate('el => el.getBoundingClientRect().toJSON()') for selector in
                        ('.history-pill', '.dock', '.utility-pill', '#terminal')]
                assert all(_no_overlap(a, b) for a, b in zip(bars, bars[1:])), bars
                assert bars[-1]['width'] >= 270

            # On small viewport (<= 650px), #minimap is hidden.
            page.set_viewport_size({'width': 600, 'height': 800})
            expect(minimap).to_be_hidden()
            expect(toggle).to_be_hidden()

            page.set_viewport_size({'width': 896, 'height': 822})
            page.locator('#more-btn').click()
            page.locator('#settings').click()
            runtime_buttons = page.locator('.runtime-actions:visible').last.locator('button')
            assert runtime_buttons.nth(1).bounding_box()['x'] >= runtime_buttons.first.bounding_box()['x'] + runtime_buttons.first.bounding_box()['width'] + 6
            page.locator('#pref-theme').select_option('dark')
            page.locator('#pref-follow').uncheck()
            page.reload()
            expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
            expect(page.locator('#pref-follow')).not_to_be_checked()
            expect(page.locator('#canvas')).to_have_class('no-grid')
            assert errors == [], errors
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
