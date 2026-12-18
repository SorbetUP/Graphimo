"""Real browser + HTTP + real IPykernel smoke test (not a mocked API)."""
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
import pytest
from playwright.sync_api import sync_playwright, expect, Error as PlaywrightError

ROOT=Path(__file__).parents[1]

def test_browser_workflow(tmp_path):
    p=tmp_path/'demo.py'
    shutil.copy(ROOT/'examples'/'demo.py', p)
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port=s.getsockname()[1]
    proc=subprocess.Popen([sys.executable, '-m', 'graphimo_core', str(p), '--port', str(port), '--no-browser'], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url=f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=.5).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            pytest.fail('Server did not start')
        with sync_playwright() as pw:
            binary=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser=pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
            page=browser.new_page(viewport={'width': 1440, 'height': 900})
            errors=[]
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('console', lambda message: errors.append(f'console {message.type}: {message.text}') if message.type == 'error' else None)
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks localhost navigation; run on desktop.')
                raise
            expect(page.locator('.node')).to_have_count(4)
            page.wait_for_function("""() => {
                const path = document.querySelector('#edges path');
                return path && Number.isFinite(Number.parseFloat(getComputedStyle(path).strokeWidth));
            }""")
            wire_width = page.locator('#edges path').first.evaluate('(el) => getComputedStyle(el).strokeWidth')
            assert float(wire_width.removesuffix('px')) >= 2.3, wire_width
            dx, dy, scale = page.evaluate('''() => {
                const world = document.querySelector('#world');
                const matrix = () => new DOMMatrix(getComputedStyle(world).transform);
                const start = matrix();
                for (const [deltaX, deltaY] of [[85, 0], [0, 60]]) {
                    document.querySelector('#canvas').dispatchEvent(new WheelEvent('wheel',
                        {deltaX, deltaY, bubbles:true, cancelable:true}));
                }
                const end = matrix();
                return [end.e-start.e, end.f-start.f, end.a/start.a];
            }''')
            assert (dx, dy, scale) == pytest.approx((-85, -60, 1), abs=.01)
            for modifier in ['Control', 'Meta']:
                page.keyboard.press(modifier+'+a')
                page.keyboard.press(modifier+'+c')
                page.keyboard.press(modifier+'+v')
                expect(page.locator('.node')).to_have_count(8)
                expect(page.locator('#edges .wire')).to_have_count(6)
                page.keyboard.press(modifier+'+z')
                expect(page.locator('.node')).to_have_count(4)
            for key in ['Delete','Backspace']:
                page.keyboard.press('Control+a')
                page.keyboard.press(key)
                expect(page.locator('.node')).to_have_count(0)
                page.keyboard.press('Control+z')
                expect(page.locator('.node')).to_have_count(4)
                expect(page.locator('#edges .wire')).to_have_count(3)
            # Cut one wire, leaving both blocks and the other branch intact.
            wire = page.locator('#edges .wire').first
            wire.locator('.wire-hit').evaluate("""path => {
                const mid = path.getPointAtLength(path.getTotalLength() / 2).matrixTransform(path.getScreenCTM());
                window.wireMid = [mid.x, mid.y];
            }""")
            page.mouse.move(*page.evaluate('window.wireMid'))
            wire.locator('.wire-cut').click(timeout=3000)
            expect(page.locator('#edges .wire')).to_have_count(2)
            expect(page.locator('.node')).to_have_count(4)
            page.locator('#undo').click()
            expect(page.locator('#edges .wire')).to_have_count(3)
            page.locator('#in-4a2b3c4d-data').click()
            unlink = page.locator('#node-4a2b3c4d .unlink')
            expect(unlink).to_be_focused()
            unlink.press('Enter')
            expect(page.locator('#node-4a2b3c4d .unlink')).to_have_count(0)
            expect(page.locator('#node-3a2b3c4d .unlink')).to_have_count(1)
            source = page.locator('#out-2a2b3c4d-0')
            sink = page.locator('#in-4a2b3c4d-data')
            for start, end in [(source, sink), (sink, source), (None, None)]:
                if start:
                    start.drag_to(end)
                else:
                    sink.click()
                    source.click()
                expect(page.locator('#edges .wire')).to_have_count(3)
                page.locator('#undo').click()
                expect(page.locator('#edges .wire')).to_have_count(2)
            page.locator('#undo').click()
            expect(page.locator('#edges .wire')).to_have_count(3)
            for target in ['3a2b3c4d', '4a2b3c4d']:
                page.locator(f'#node-{target}').hover()
                page.locator(f'#node-{target} .node-run').click()
                expect(page.locator(f'#node-{target}')).to_have_attribute('data-status', 'valid', timeout=45000)
            expect(page.locator('.node[data-status="valid"]')).to_have_count(4, timeout=45000)
            expect(page.locator('#node-4a2b3c4d img').first).to_be_visible(timeout=5000)
            table_sizes = page.evaluate("""async () => {
                const { renderTable } = await import('/assets/renderers.js');
                const table = { columns: ['value'], rows: Array.from({length: 80}, (_, i) => [i]), total_rows: 80 };
                const compact = { columns: ['model', 'score'], rows: [['MLP', .91], ['MAE', .16], ['Llama', .28], ['GAN', 1.58]], total_rows: 4 };
                return [...[renderTable(table, false), renderTable(table, true)], renderTable(compact, false)].map(view => ({
                    rows: view.querySelectorAll('tbody tr').length,
                    pager: view.querySelector('.table-count').textContent,
                }));
            }""")
            assert table_sizes[0]['rows'] == 2, table_sizes
            assert table_sizes[0]['pager'] == '80 / 80 rows · 1/40', table_sizes
            assert table_sizes[1]['rows'] == 30, table_sizes
            assert table_sizes[2]['rows'] == 4, table_sizes
            assert table_sizes[2]['pager'] == '4 / 4 rows · 1/1', table_sizes
            page.locator('#more-btn').click()
            page.locator('#artifacts-action').click()
            expect(page.locator('#components')).to_contain_text('Manual')
            page.locator('#history-tabs button[data-history-tab="files"]').click()
            expect(page.locator('#components')).to_contain_text('python-checkpoint')
            expect(page.locator('#components')).to_contain_text('run-output')
            page.locator('#add-tool').click()
            expect(page.locator('#library')).to_be_hidden()
            page.locator('#node-2a2b3c4d').hover()
            # Switching drawers within one frame must not cancel the camera fit.
            fast_switch = page.evaluate("""() => {
                const zoom = () => parseInt(document.querySelector('#zoom-label').textContent);
                const before = zoom();
                document.querySelector('#add-tool').click();
                document.querySelector('#logs-btn').click();
                const during = zoom();
                document.querySelector('#close-term').click();
                return [before, during, zoom()];
            }""")
            assert fast_switch[1] < fast_switch[0] == fast_switch[2], fast_switch
            zoom_before_code = page.locator('#zoom-label').inner_text()
            page.get_by_role('button', name='Open code for normalize', exact=True).click()
            expect(page.locator('#inspector')).to_be_visible()
            target_bounds = page.evaluate("""() => {
                const panel = document.querySelector('#inspector').getBoundingClientRect();
                const canvas = document.querySelector('#canvas').getBoundingClientRect();
                const r = document.querySelector('#node-2a2b3c4d').getBoundingClientRect();
                return {left:r.left, right:r.right, top:r.top, bottom:r.bottom,
                    canvasLeft:canvas.left, canvasTop:canvas.top, canvasBottom:canvas.bottom,
                    panelLeft:panel.left};
            }""")
            assert target_bounds['left'] >= target_bounds['canvasLeft']
            assert target_bounds['right'] <= target_bounds['panelLeft'] - 8, target_bounds
            assert target_bounds['top'] >= target_bounds['canvasTop']
            assert target_bounds['bottom'] <= target_bounds['canvasBottom'], target_bounds
            assert int(page.locator('#zoom-label').inner_text().removesuffix('%')) < int(zoom_before_code.removesuffix('%'))
            code=page.get_by_role('textbox', name='Python code for normalize')
            assert code.input_value().startswith('# graphimo:node')
            field=page.get_by_role('textbox', name='Inline scale')
            field.fill('2.0')
            field.press('Enter')
            expect(page.locator('#node-2a2b3c4d')).to_have_attribute('data-status', 'stale', timeout=8000)
            expect(page.locator('#node-1a2b3c4d')).to_have_attribute('data-status', 'valid')
            for target in ['3a2b3c4d', '4a2b3c4d']:
                page.locator(f'#node-{target}').hover()
                page.locator(f'#node-{target} .node-run').click()
                expect(page.locator(f'#node-{target}')).to_have_attribute('data-status', 'valid', timeout=45000)
            expect(page.locator('.node[data-status="valid"]')).to_have_count(4, timeout=45000)
            with page.expect_response('**/api/run'):
                page.locator('#code-run').click()
            expect(page.locator('#stop')).to_be_disabled(timeout=45000)
            expect(page.locator('#code-run')).to_be_enabled(timeout=45000)
            expect(page.locator('.node[data-status="valid"]')).to_have_count(4, timeout=45000)
            expect(page.locator('#node-2a2b3c4d')).to_have_attribute('data-status', 'valid', timeout=45000)
            page.locator('#close-inspector').click()
            assert page.locator('#zoom-label').inner_text() == zoom_before_code
            page.locator('#add-tool').click()
            expect(page.locator('#library')).to_be_visible()
            page.locator('.palette-card').filter(has_text='normalize').first.click()
            expect(page.locator('.node')).to_have_count(5)
            new=page.locator('.node').filter(has_text='normalize').last
            expect(new).to_have_attribute('data-status', 'blocked')
            ident=new.get_attribute('id').removeprefix('node-')
            page.keyboard.press('Shift+Digit1')
            page.locator('#out-1a2b3c4d-0').click()
            page.locator(f'#in-{ident}-data').click()
            expect(page.locator(f'#node-{ident}')).not_to_have_attribute('data-status', 'blocked', timeout=8000)
            page.locator('#more-btn').click()
            page.locator('#settings').click()
            for removed_id in ('#fit-menu', '#zoom-reset', '#source-btn', '#reload', '#export-graph-json'):
                assert page.locator(removed_id).count() == 0, removed_id
            page.locator('#close-settings').click()
            page.keyboard.press('Shift+Digit1')
            if os.environ.get('GRAPHIMO_SCREENSHOT'):
                page.screenshot(path=os.environ['GRAPHIMO_SCREENSHOT'])
            page.locator('#more-btn').click()
            page.locator('#settings').click()
            page.locator('#pref-grid').uncheck()
            page.locator('#close-settings').click()
            expect(page.locator('#canvas')).to_have_class('no-grid')
            page.locator('#pan-tool').click()
            expect(page.locator('#pan-tool')).to_have_attribute('aria-pressed', 'true')
            page.locator('#select-tool').click()
            page.locator('#add-tool').click()
            page.locator('#new-group').click()
            page.locator('#ask-confirm').click()
            group = page.locator('.node[data-kind="group"]').last
            group.hover(timeout=5000)
            group.locator('.node-open').click()
            expect(page.locator('#scope-back')).to_be_visible()
            expect(page.locator('#group-interface')).to_have_count(0)
            output = page.locator('#node-group_outputs')
            output.locator('.handle.in').click()
            expect(output.locator('.unlink')).to_be_focused()
            output.locator('.unlink').press('Enter')
            expect(output.locator('.unlink')).to_have_count(0)
            identity = page.locator('.node').filter(has_text='identity').first
            identity.locator('.handle.out').click()
            output.locator('.handle.in').click()
            expect(output.locator('.unlink')).to_have_count(1)
            identity.locator('.port.input').first.hover()
            identity.locator('.unlink').click()
            expect(identity.locator('.unlink')).to_have_count(0)
            identity.locator('.node-header').drag_to(page.locator('#node-group_inputs'))
            expect(page.locator('#node-group_inputs')).to_contain_text('value_2')
            expect(identity.locator('.unlink')).to_have_count(1)
            page.locator('#node-group_inputs .add-group-input').click(timeout=4000)
            page.locator('#ask-confirm').click()
            expect(page.locator('#node-group_inputs')).to_contain_text('features')
            inputs = page.locator('#node-group_inputs')
            identity.locator('.handle.out').click()
            identity.locator('.node-header').click(button='right')
            page.locator('#context-clear').click(timeout=3000)
            expect(page.locator('.node.selected,.handle.pending,.minimap-node.selected')).to_have_count(0)
            for card in [inputs, output]:
                card.locator('.reset-ports').click(timeout=3000)
                page.locator('#ask-confirm').click()
                expect(card.locator('.reset-ports')).to_be_disabled()
                page.locator('#undo').click()
                expect(card.locator('.reset-ports')).to_be_enabled()
            identity.locator('.node-header').click(button='right')
            page.locator('#context-ports').click(timeout=3000)
            page.locator('#ask-confirm').click()
            expect(inputs.locator('.handle.out')).to_have_count(0)
            expect(output.locator('.unlink')).to_have_count(0)
            page.locator('#undo').click()
            expect(inputs.locator('.handle.out')).to_have_count(3)
            expect(output.locator('.unlink')).to_have_count(1)
            page.locator('#scope-back').click()
            expect(group.locator('[aria-label="Input features"]')).to_have_count(1)
            page.locator('#add-tool').click()
            page.locator('[data-category="controls"]').click()
            page.get_by_role('button', name='Place control · Slider').click()
            standalone = page.locator('.node.selected .widget input[type=range]')
            expect(standalone).to_be_enabled(timeout=30000)
            untouched = page.locator('.node:not(.selected)').first.element_handle()
            with page.expect_response('**/api/widget'):
                standalone.press('ArrowRight')
            expect(standalone).to_have_value('0.6')
            assert untouched.evaluate('node => node.isConnected')
            page.locator('.node.selected .node-heading strong').dblclick(timeout=4000)
            page.locator('.code-function-label').get_by_text('Rename').click(timeout=5000)
            page.locator('#ask-input').fill('learning_rate')
            page.locator('#ask-confirm').click()
            expect(page.locator('.node-heading strong', has_text='learning_rate')).to_be_visible()
            assert 'def learning_rate(' in p.read_text()
            assert not errors, errors
            assert 'scale=2.0' in p.read_text()
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()



def test_external_file_change_offers_reload_action(tmp_path):
    p = tmp_path / 'demo.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', p)
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(p), '--port', str(port), '--no-browser'],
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
            pytest.fail('Graphimo server did not start')

        with sync_playwright() as pw:
            binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser = pw.chromium.launch(
                executable_path=binary,
                headless=True,
                args=['--no-sandbox'] if binary else [],
            )
            page = browser.new_page(viewport={'width': 1280, 'height': 800})
            try:
                page.goto(url)
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks localhost navigation; run on desktop.')
                raise

            expect(page.locator('#node-1a2b3c4d')).to_be_visible()
            # Modify the file on disk outside Graphimo.
            p.write_text(p.read_text().replace('n=12', 'n=20', 1))
            # Trigger a mutation that hits check_disk().
            page.locator('#node-2a2b3c4d .port-input-control').first.fill('4.0')
            page.locator('#node-2a2b3c4d .port-input-control').first.press('Enter')

            reload_btn = page.locator('#notice .toast-action')
            expect(reload_btn).to_be_visible()
            expect(reload_btn).to_have_text('Reload from disk')
            reload_btn.click()
            expect(page.locator('#notice')).to_be_hidden()
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
