"""Browser regressions for ordered MetaBlock requests."""
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from graphimo_web.extensions import ExtensionManager
from graphimo_web.project import Project

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize('scenario', ['scope', 'navigation_edit', 'reopen', 'late_error', 'two_edits'])
def test_ordered_meta_requests(tmp_path, scenario):
    notebook = tmp_path / 'concurrency.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', notebook)
    project = Project(notebook)
    try:
        manager = ExtensionManager(project)
        first = manager.create('pytorch.model', 'FirstModel', {'template': 'llama_decoder_layer'})
        second = manager.create('pytorch.model', 'SecondModel', {'template': 'self_attention'})
    finally:
        project.close()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen([sys.executable, '-m', 'graphimo_web', str(notebook), '--port', str(port), '--no-browser'], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=.5).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            pytest.fail('server did not start')
        with sync_playwright() as pw:
            binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
            page = browser.new_page(viewport={'width': 1600, 'height': 1200})
            page.goto(url)
            page.evaluate('''async id => {
                window.messages = [];
                window.openModel = async id => (await import('/assets/meta.js')).openMeta(id, null, (m, e) => window.messages.push([m, e]), () => {});
                await window.openModel(id);
            }''', first['id'])
            page.locator('#meta-nodes > [data-element="layer_instance"]').dispatch_event('click')
            page.locator('#meta-inspector').click()
            repeat = page.locator('#meta-right label').filter(has_text='repeat').locator('input')
            expect(repeat).to_have_count(1)
            page.evaluate('''fail => {
                const original = window.fetch;
                window.calls = [];
                window.fetch = async (url, options) => {
                    const path = String(url);
                    if (!path.includes('/api/meta/')) return original(url, options);
                    const body = JSON.parse(options.body);
                    window.calls.push({path, body});
                    if (path.includes('/api/meta/edit/') && !window.editHeld) {
                        window.editHeld = true;
                        const response = fail ? new Response(JSON.stringify({detail: 'delayed failure'}), {status: 400}) : await original(url, options);
                        await new Promise(resolve => { window.releaseEdit = resolve; });
                        return response;
                    }
                    return original(url, options);
                };
            }''', scenario == 'late_error')
            repeat.evaluate("input => { input.value = '2'; input.dispatchEvent(new Event('change', {bubbles: true})); }")
            page.wait_for_function('() => !!window.releaseEdit')
            if scenario in ('scope', 'navigation_edit'):
                page.locator('#meta-group-shortcut').dispatch_event('click')
                if scenario == 'navigation_edit':
                    repeat.evaluate("input => { input.value = '3'; input.dispatchEvent(new Event('change', {bubbles: true})); }")
            elif scenario == 'reopen':
                page.evaluate('id => { window.reopened = window.openModel(id); }', first['id'])
            elif scenario == 'late_error':
                page.evaluate('id => { window.reopened = window.openModel(id); }', second['id'])
                expect(page.locator('#meta-title')).to_contain_text('SecondModel')
            else:
                repeat.evaluate("input => { input.value = '3'; input.dispatchEvent(new Event('change', {bubbles: true})); }")
            if scenario != 'late_error':
                # No subsequent operation for this model reaches the server yet.
                page.wait_for_timeout(150)
                assert len(page.evaluate('window.calls')) == 1
            page.evaluate('window.releaseEdit()')
            if scenario in ('scope', 'navigation_edit'):
                page.wait_for_function("() => window.calls.some(call => call.path.endsWith('/meta/view'))")
                expect(page.locator('#meta-breadcrumbs')).to_contain_text('group:')
                calls = page.evaluate('window.calls')
                assert '/meta/view' in calls[1]['path']
                if scenario == 'navigation_edit':
                    page.wait_for_function("() => window.calls.filter(call => call.path.includes('/meta/edit/')).length === 2")
                    page.wait_for_function("() => window.calls.filter(call => call.path.endsWith('/meta/view')).length === 2")
                page.locator('#meta-breadcrumbs button').first.dispatch_event('click')
                expect(page.locator('#meta-nodes > [data-element="layer_instance"]')).to_be_attached()
                page.locator('#meta-nodes > [data-element="layer_instance"]').dispatch_event('click')
                expect(page.locator('#meta-right label').filter(has_text='repeat').locator('input')).to_have_value('3' if scenario == 'navigation_edit' else '2')
            elif scenario == 'reopen':
                page.evaluate('window.reopened')
                page.locator('#meta-nodes > [data-element="layer_instance"]').dispatch_event('click')
                expect(page.locator('#meta-right label').filter(has_text='repeat').locator('input')).to_have_value('2')
            elif scenario == 'late_error':
                page.wait_for_timeout(150)
                assert page.evaluate('window.messages') == []
                assert 'delayed failure' not in page.locator('#meta-error').inner_text()
                expect(page.locator('#meta-title')).to_contain_text('SecondModel')
            else:
                page.wait_for_function('() => window.calls.length === 2')
                expect(page.locator('#meta-right label').filter(has_text='repeat').locator('input')).to_have_value('3')
                calls = page.evaluate('window.calls')
                assert calls[1]['body']['revision'] != calls[0]['body']['revision']
                assert calls[0]['body']['scope'] == calls[1]['body']['scope']
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)
