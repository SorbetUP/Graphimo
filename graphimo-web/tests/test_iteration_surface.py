"""The iteration caption and inline previous-run comparison, driven through the real server."""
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


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@pytest.fixture
def server(tmp_path):
    notebook = tmp_path / 'demo.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', notebook)
    port = free_port()
    process = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(notebook), '--port', str(port), '--no-browser'],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    url = f'http://127.0.0.1:{port}'
    try:
        for _ in range(160):
            try:
                urllib.request.urlopen(url, timeout=.5).close()
                break
            except Exception:
                time.sleep(.25)
        else:
            raise RuntimeError('the server never answered')
        token = json.load(urllib.request.urlopen(url + '/api/bootstrap'))['token']
        yield url, token
    finally:
        process.terminate()
        process.wait(timeout=15)


def call(url, token, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        url + path, data=data, method='POST' if data else 'GET',
        headers={'Content-Type': 'application/json', 'X-Graphimo-Token': token},
    )
    return json.load(urllib.request.urlopen(request, timeout=120))


def settled(url, token):
    for _ in range(400):
        state = call(url, token, '/api/state')
        if not state['busy']:
            return state
        time.sleep(.2)
    raise AssertionError('the run never settled')


def test_inline_previous_run_comparison_on_changed_card(server):
    url, token = server
    call(url, token, '/api/run', {})
    settled(url, token)
    call(url, token, '/api/run', {'force': True})
    settled(url, token)
    normalize = next(n for n in call(url, token, '/api/state')['instances'] if n['function'] == 'normalize')
    call(url, token, '/api/edit/binding', {'id': normalize['id'], 'input': 'scale', 'expression': '2.5'})
    call(url, token, '/api/run', {})
    state = settled(url, token)

    words = {n['function']: n['runtime']['iteration'] for n in state['instances']}
    assert words['normalize']['why'] == 'mine', words['normalize']
    assert words['summarize']['why'] == 'upstream', words['summarize']
    assert words['generate']['changed'] is False, words['generate']

    with sync_playwright() as pw:
        binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
        page = browser.new_page(viewport={'width': 1500, 'height': 950})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: errors.append(f'console {m.type}: {m.text}') if m.type == 'error' else None)
        try:
            try:
                page.goto(url, wait_until='networkidle')
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks localhost navigation; run on desktop.')
                raise
            expect(page.locator('.node-iteration.changed').first).to_be_visible(timeout=20000)
            captions = [page.locator('.node-iteration').nth(i).inner_text()
                        for i in range(page.locator('.node-iteration').count())]
            assert any('changed' in c for c in captions), captions
            assert any('unchanged' in c for c in captions), captions
            assert page.locator('.node-iteration.changed').count() >= 2

            changed_card = page.locator('.node', has=page.locator('.node-iteration.changed')).first
            toggle = changed_card.locator('button.node-iteration.changed')
            expect(toggle).to_be_visible()
            expect(toggle).to_have_attribute('aria-expanded', 'false')
            assert changed_card.locator('.node-compare-body').count() == 0

            toggle.click()
            compare_body = changed_card.locator('.node-compare-body')
            expect(compare_body).to_be_visible(timeout=15000)
            assert compare_body.inner_text().strip(), 'previous run output should be populated'
            head = changed_card.locator('.node-compare-head').inner_text().lower()
            assert 'previous' in head, head
            expect(toggle).to_have_attribute('aria-expanded', 'true')

            toggle.click()
            expect(changed_card.locator('.node-compare-body')).to_have_count(0, timeout=10000)
            expect(toggle).to_have_attribute('aria-expanded', 'false')
            assert not errors, errors
        finally:
            browser.close()
