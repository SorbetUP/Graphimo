"""Check the local terminal and the embedded ByHand reference."""
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import re
import pytest
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

ROOT = Path(__file__).parents[1]


def test_terminal_and_byhand_reference(tmp_path):
    project_file = tmp_path / 'demo.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', project_file)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]

    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_web', str(project_file), '--port', str(port), '--no-browser'],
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
            page = browser.new_page(viewport={'width': 747, 'height': 822})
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

            assert page.locator('#minimap').bounding_box()['x'] < 15
            page.locator('#more-btn').click()
            expect(page.locator('#more-menu')).not_to_contain_text('Run graph')
            expect(page.locator('#more-menu #group-selection')).to_have_count(0)
            page.locator('#more-btn').click()
            if os.name == 'posix':
                page.locator('#logs-btn').click()
                expect(page.locator('#terminal')).to_be_visible()
                expect(page.locator('#logs')).to_be_hidden()
                expect(page.locator('#terminal .panel-tabs')).to_have_count(0)
                expect(page.locator('.xterm-rows')).to_contain_text(re.compile(r'\S'), timeout=15000)
                page.keyboard.type('echo $((321+654))')
                page.keyboard.press('Enter')
                expect(page.locator('.xterm-rows')).to_contain_text('975', timeout=10000)
                page.locator('#close-term').click()

            page.locator('#add-tool').click()
            expect(page.locator('.library-tabs button')).to_have_count(3)
            page.locator('[data-palette-entry="byhand.pytorch"]').click()
            frame = page.frame_locator('#byhand')
            layer = frame.locator('g.node[data-id="deltalayer"]').first
            expect(layer).to_be_visible()
            expect(frame.locator('body')).to_contain_text('import torch')
            for theme in ('dark', 'light'):
                page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
                background = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--surface').trim()")
                expect(frame.locator('html')).to_have_css('color-scheme', theme)
                assert frame.locator('html').evaluate("el => getComputedStyle(el).getPropertyValue('--surface').trim()") == background
            before = frame.locator('g.node').count()
            layer.dblclick()
            expect(page.locator('#undo')).to_be_enabled()
            assert frame.locator('g.node').count() > before
            page.locator('#undo').click()
            expect(frame.locator('g.node')).to_have_count(before)
            page.locator('#redo').click()
            assert frame.locator('g.node').count() > before
            page.locator('#model-logs').click()
            expect(page.locator('#logs')).to_be_visible()
            page.locator('#close-logs').click()
            page.locator('#model-back').click()
            expect(page.locator('.node')).to_have_count(5)
            assert page.locator('.node[data-kind="meta"]').evaluate('''card => {
                const a = card.getBoundingClientRect();
                return [...document.querySelectorAll('.node')].every(other => {
                    const b = other.getBoundingClientRect();
                    return other === card || a.right <= b.left || a.left >= b.right ||
                           a.bottom <= b.top || a.top >= b.bottom;
                });
            }''')
            page.reload()
            card = page.locator('.node[data-kind="meta"]')
            card.hover()
            card.locator('.node-open').click()
            expect(layer).to_be_visible()
            frame.get_by_role('button', name='Edit', exact=True).click()
            source = frame.locator('.model-source')
            tiny = 'import torch\ndef build_model():\n    return torch.nn.Linear(3, 2)\n'
            source.fill(tiny)
            frame.get_by_role('button', name='Save', exact=True).click()
            expect(frame.locator('.model-message')).to_contain_text('Saved')
            page.reload()
            card.hover()
            card.locator('.node-open').click()
            expect(source).to_have_value(tiny)
            import importlib.util
            if importlib.util.find_spec('torch'):
                frame.get_by_role('button', name='Run', exact=True).click()
                expect(frame.locator('.model-message')).to_contain_text('8 parameters', timeout=45000)
                expect(frame.locator('.module-tree')).to_contain_text('Linear')
            page.locator('#model-back').click()
            expect(card).to_be_visible()
            assert errors == [], errors
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
