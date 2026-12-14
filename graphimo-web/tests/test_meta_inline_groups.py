"""Inline group projections are isolated by occurrence and never change edit scope."""
import copy
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from graphimo_web.extensions import ExtensionManager
from graphimo_web.project import Project
from graphimo_web.addons.pytorch.schema import state_to_dict
from graphimo_web.addons.pytorch.templates import create_template_state

ROOT = Path(__file__).parents[1]


def test_inline_group_occurrences_nested_navigation_and_edit(tmp_path):
    notebook = tmp_path / 'inline.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', notebook)
    project = Project(notebook)
    try:
        manager = ExtensionManager(project)
        created = manager.create('pytorch.model', 'InlineModel', {'template': 'llama_decoder_layer'})
        valid = manager.create('pytorch.model', 'ValidInline', {'template': 'self_attention'})
        record = manager.load(created['id'])
        state = record['state']
        root_group = state['groups'][0]
        second = copy.deepcopy(state['entrypoints'][0]['group_instances'][0])
        second.update(id='second_instance', name='second')
        state['entrypoints'][0]['group_instances'].append(second)
        other = state_to_dict(create_template_state(created['id'], template='self_attention'))['groups'][0]
        root_group['group_instances'].append({'id': 'nested_instance', 'group_id': other['id'], 'name': 'nested', 'repeat': 1, 'params': {}})
        state['groups'].append(other)
        manager.save(record)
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
            raise AssertionError('server did not start')
        with sync_playwright() as pw:
            binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
            page = browser.new_page(viewport={'width': 1600, 'height': 1200})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(url)
            page.evaluate("""async id => { const {openMeta} = await import('/assets/meta.js'); await openMeta(id, null, () => {}, () => {}); }""", created['id'])
            first = page.locator('#meta-nodes > [data-element="layer_instance"]')
            second_card = page.locator('#meta-nodes > [data-element="second_instance"]')
            first.locator('.meta-expand-group').first.click()
            expect(first.locator('.meta-child-node').first).to_be_attached()
            expect(first.locator('.meta-child-wire').first).to_be_attached()
            if os.environ.get('GRAPHIMO_INLINE_SCREENSHOT'):
                page.screenshot(path=os.environ['GRAPHIMO_INLINE_SCREENSHOT'])
            # Expansion is independent for two instances of the same definition.
            second_card.locator('.meta-expand-group').first.dispatch_event('click')
            expect(second_card.locator('.meta-child-node').first).to_be_attached()
            first.locator('.meta-expand-group').first.dispatch_event('click')
            expect(first.locator('.meta-expanded-group')).to_have_count(0)
            assert second_card.locator('.meta-child-node').count() > 0
            first.locator('.meta-expand-group').first.dispatch_event('click')
            expect(first.locator('.meta-child-node').first).to_be_attached()
            nested = first.locator('.meta-child-node[data-element="nested_instance"]')
            nested.locator('.meta-expand-group').first.dispatch_event('click')
            expect(nested.locator('.meta-expanded-group .meta-child-node').first).to_be_attached()
            child = nested.locator('.meta-expanded-group .meta-child-select').first
            child.dispatch_event('click')
            page.locator('#meta-inspector').click()
            expect(page.locator('#meta-right')).to_contain_text('Open this group scope')
            page.get_by_role('button', name='Open scope to edit').click()
            expect(page.locator('#meta-breadcrumbs')).to_contain_text('group:' + other['id'])
            layer = page.locator('#meta-nodes > .meta-layer').first
            layer.dispatch_event('click')
            page.get_by_role('button', name='Rename', exact=True).click()
            page.locator('#ask-dialog input').fill('renamed_inline')
            page.locator('#ask-confirm').click()
            expect(page.locator('#meta-nodes > .meta-layer').first).to_have_attribute('aria-label', 'renamed_inline (' + other['elements'][0]['kind'] + ')')
            page.locator('#meta-close').click()
            page.evaluate("""async id => { const {openMeta} = await import('/assets/meta.js'); await openMeta(id, null, () => {}, () => {}); }""", created['id'])
            expect(page.locator('#meta-nodes > [data-element="layer_instance"] .meta-expand-group').first).to_have_attribute('aria-expanded', 'false')
            for instance in ('layer_instance', 'second_instance'):
                card = page.locator(f'#meta-nodes > [data-element="{instance}"]')
                card.locator('.meta-expand-group').first.dispatch_event('click')
                nested = card.locator('.meta-child-node[data-element="nested_instance"]')
                expect(nested).to_be_attached()
                nested.locator('.meta-expand-group').first.dispatch_event('click')
                expect(nested.get_by_role('button', name='Select renamed_inline')).to_be_attached()
            before = page.locator('#meta-world').get_attribute('style')
            page.locator('#meta-zoom-in').click()
            assert page.locator('#meta-world').get_attribute('style') != before
            page.locator('#meta-close').click()
            page.evaluate("async id => { const {openMeta} = await import('/assets/meta.js'); await openMeta(id, null, () => {}, () => {}); }", created['id'])
            # Hold an old child response across close/reopen; it must not populate the new view.
            page.evaluate("""() => {
                const original = window.fetch; window.originalInlineFetch = original;
                window.releaseInlineView = null;
                window.fetch = async (...args) => {
                    const response = await original(...args);
                    if (String(args[0]).endsWith('/api/meta/view') && JSON.parse(args[1].body).scope?.startsWith('group:')) {
                        await new Promise(resolve => { window.releaseInlineView = resolve; });
                    }
                    return response;
                };
            }""")
            page.locator('#meta-nodes > [data-element="layer_instance"] .meta-expand-group').first.dispatch_event('click')
            page.wait_for_function('() => window.releaseInlineView !== null')
            page.locator('#meta-close').click()
            page.evaluate("""async id => { const {openMeta} = await import('/assets/meta.js'); await openMeta(id, null, () => {}, () => {}); }""", created['id'])
            page.evaluate('window.releaseInlineView()')
            expect(page.locator('.meta-expanded-group')).to_have_count(0)
            # Recursive definitions stop at the current ancestor path.
            page.evaluate("""groupId => {
                window.fetch = async (...args) => {
                    const response = await window.originalInlineFetch(...args);
                    if (!String(args[0]).endsWith('/api/meta/view') || JSON.parse(args[1].body).scope !== 'group:' + groupId) return response;
                    const view = await response.json();
                    const sample = view.elements.find(item => item.group_id);
                    view.elements.push({ ...sample, id: 'recursive', name: 'recursive', group_id: groupId });
                    return new Response(JSON.stringify(view), {status: response.status, headers: response.headers});
                };
            }""", root_group['id'])
            first = page.locator('#meta-nodes > [data-element="layer_instance"]')
            first.locator('.meta-expand-group').first.dispatch_event('click')
            recursive = first.locator('.meta-child-node[data-element="recursive"]')
            expect(recursive).to_be_attached()
            recursive.locator('.meta-expand-group').dispatch_event('click')
            expect(recursive).to_contain_text('Recursive group')
            # The generated source tracks a selected child in a valid model.
            page.locator('#meta-close').click()
            page.evaluate("async id => { const {openMeta} = await import('/assets/meta.js'); await openMeta(id, null, () => {}, () => {}); }", valid['id'])
            card = page.locator('#meta-nodes > [data-element="attention_instance"]')
            card.locator('.meta-expand-group').first.dispatch_event('click')
            q_proj = card.get_by_role('button', name='Select q_proj', exact=True)
            expect(q_proj).to_be_attached()
            q_proj.dispatch_event('click')
            expect(page.locator('#meta-code-pane .meta-code-line.is-highlighted').first).to_be_attached()
            before = page.locator('#meta-world').get_attribute('style')
            work = page.locator('#meta-work').bounding_box()
            page.mouse.move(work['x'] + 30, work['y'] + work['height'] - 35)
            page.mouse.down()
            page.mouse.move(work['x'] + 80, work['y'] + work['height'] - 20)
            page.mouse.up()
            assert page.locator('#meta-world').get_attribute('style') != before
            assert not errors
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)
