"""Offline visual smoke test: intercepted HTTP, real Chromium, no kernel calls.

The real backend-to-browser workflow remains in test_browser.py.
"""
import json
import mimetypes
import os
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright
from graphimo_core.project import Project

ROOT = Path(__file__).parents[1]
WEB = ROOT / 'graphimo_core' / 'web'


def test_visual_browser(tmp_path):
    file = tmp_path / 'demo.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', file)
    project = Project(file)
    try:
        state = project.view()
    finally:
        project.close()
    # Deterministic UI-only fixtures. This does not claim successful kernel execution.
    source = next(n for n in state['instances'] if n['function'] == 'generate')
    source['runtime'] = {
        'status': 'valid',
        'ports': [{'type': 'list', 'text': 'builtins.list'}],
        'outputs': [{'application/vnd.graphimo.table+json': {
            'columns': ['Model', 'Metrics'],
            'rows': [['Tiny Llama', 'Tok 0.2813 · PPL 7.7']],
            'total_rows': 1,
        }}, {'image/svg+xml': '<svg xmlns="http://www.w3.org/2000/svg" width="500" height="800"><rect width="500" height="800" fill="#78a"/></svg>'}],
    }
    source['history'] = [{'id': 'snapshot-12345678', 'run_id': 'run-12345678', 'at': 1796000000, 'seconds': 1.25, 'restorable': True, 'ports': source['runtime']['ports']}]
    target = next(n for n in state['instances'] if n['function'] == 'normalize')
    target['definition']['kind'] = 'group'
    target['runtime'] = {'status': 'idle', 'ports': [{'type': 'list', 'text': 'builtins.list'}], 'outputs': []}
    error_node = next(n for n in state['instances'] if n['function'] == 'summarize')
    error_node['runtime'] = {'status': 'error', 'ports': [], 'outputs': []}
    error_node['position'] = {'x': 700, 'y': 250}
    stale_node = next(n for n in state['instances'] if n['function'] == 'plot')
    stale_node['runtime'] = {'status': 'stale', 'ports': [], 'outputs': []}
    stale_node['position'] = {'x': 700, 'y': 500}
    # Put an unrelated card between a connected source and target. The root
    # cable must take a clear lane around it instead of drawing over its UI.
    target['position'] = {'x': 1000, 'y': 0}
    blocker = {**source, 'id': 'blocker-node', 'function': 'intermediate', 'variable': 'g_intermediate',
               'position': {'x': 520, 'y': 0, 'width': 260, 'height': 220},
               'runtime': {'status': 'idle', 'ports': [], 'outputs': []}}
    blocker['history'] = [dict(source['history'][0], id='another-snapshot', run_id='other-run')]
    state['instances'].append(blocker)
    state['logs'] = [
        {'node': 'system', 'text': 'Run started · generate', 'run_id': 'run-1234', 'kind': 'run_start', 'at': 1796000000},
        {'node': source['id'], 'text': 'Started', 'run_id': 'run-1234', 'kind': 'node_start', 'at': 1796000001},
        {'node': source['id'], 'text': 'Verbose stream output', 'run_id': 'run-1234', 'kind': 'stdout', 'at': 1796000002},
        {'node': source['id'], 'text': 'Completed in 1.25s', 'run_id': 'run-1234', 'kind': 'node_end', 'at': 1796000003},
        {'node': 'system', 'text': 'Run failed', 'run_id': 'bad12345', 'kind': 'run_end', 'at': 1796000003},
        {'node': 'system', 'text': 'Run interrupted', 'run_id': 'stop1234', 'kind': 'run_end', 'at': 1796000003},
        {'node': 'system', 'text': 'Run completed', 'run_id': 'run-1234', 'kind': 'run_end', 'at': 1796000004},
    ]
    edit_actions = []
    layout_actions = []

    def route_request(route):
        path = route.request.url.split('graphimo.invalid', 1)[-1].split('?', 1)[0]
        if path == '/api/snapshot':
            route.fulfill(json={'id': 'snapshot-12345678', 'run_id': 'run-12345678',
                                'comparison': {'latest_run_id': 'new12345', 'same_source': False,
                                               'same_inputs': True, 'changed': True, 'delta_seconds': -0.5},
                                'at': 1796000000, 'seconds': 1.25, 'restorable': True, 'ports': source['runtime']['ports'], 'outputs': [{'application/json': {'snapshot': True}}]})
        elif path in ('/api/edit/source', '/api/edit/add'):
            edit_actions.append((path, json.loads(route.request.post_data)))
            route.fulfill(json={'id': 'placed-control'} if path.endswith('/add') else {'ok': True})
        elif path == '/api/layout':
            payload = json.loads(route.request.post_data)
            layout_actions.append(payload)
            node = next(n for n in state['instances'] if n['id'] == payload['id'])
            node['position'] = {k: payload[k] for k in ('x', 'y', 'width', 'height') if k in payload}
            route.fulfill(json={'ok': True})
        elif path == '/api/presets':
            route.fulfill(json=[
                {'id': 'lfw_classifier', 'name': 'LFW face recognition · sklearn', 'description': 'PCA + logistic regression', 'requirements': 'scikit-learn · downloads LFW'},
                {'id': 'digits_mlp', 'name': 'Digits MLP · PyTorch', 'description': 'Offline digit classifier', 'requirements': 'scikit-learn · PyTorch'},
                {'id': 'text_stats', 'name': 'Text stats · Python', 'description': 'Tokenize and count text', 'requirements': 'Python standard library'},
            ])
        elif path == '/api/presets/install':
            route.fulfill(json={'preset': 'digits_mlp', 'ids': ['preset000'], 'functions': ['load_digits']})
        elif path == '/api/export/python':
            route.fulfill(body=b'PK\x03\x04demo', headers={
                'Content-Type': 'application/zip',
                'Content-Disposition': 'attachment; filename="graphimo-python-project.zip"',
            })
        elif path == '/api/artifacts':
            route.fulfill(json={'items': [{'artifact_id': 'a' * 64, 'kind': 'dataset', 'size_bytes': 1536, 'created_unix': 1796000000, 'pins': ['demo']}], 'next_cursor': None})
        elif path in ('/api/bootstrap', '/api/state'):
            data = {'/api/bootstrap': {'token': 'fixture'}, '/api/state': state}[path]
            route.fulfill(json=data)
        elif path == '/' or path.startswith('/assets/'):
            asset = WEB / ('index.html' if path == '/' else path.removeprefix('/assets/'))
            if asset.is_file():
                route.fulfill(body=asset.read_bytes(), content_type=mimetypes.guess_type(str(asset))[0] or 'application/octet-stream')
            else:
                route.fulfill(status=404, body='Not found')
        else:
            route.abort()

    with sync_playwright() as pw:
        binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900}, color_scheme='light')
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.route('**/*', route_request)
            try:
                page.goto('https://graphimo.invalid/')
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks offline navigation too.')
                raise
            expect(page.locator('.node')).to_have_count(len(state['instances']))
            page.locator('#more-btn').click()
            page.locator('#settings').click()
            page.locator('#fit-menu').click()
            fit_metrics = page.evaluate("""() => {
                const canvas = document.querySelector('#canvas').getBoundingClientRect();
                const nodes = [...document.querySelectorAll('.node')].map(node => node.getBoundingClientRect());
                const left = Math.min(...nodes.map(rect => rect.left));
                const right = Math.max(...nodes.map(rect => rect.right));
                return {
                    contained: nodes.every(rect => rect.left >= canvas.left - 1 && rect.right <= canvas.right + 1
                        && rect.top >= canvas.top - 1 && rect.bottom <= canvas.bottom + 1),
                    widthFill: (right - left) / canvas.width,
                };
            }""")
            assert fit_metrics['contained'], fit_metrics
            assert .80 <= fit_metrics['widthFill'] <= .99, fit_metrics
            edge_index = next(i for i, edge in enumerate(state['edges']) if edge['source'] == source['id'] and edge['target'] == target['id'])
            routed_wire = page.evaluate("""index => {
                const path = document.querySelectorAll('#edges .edge-halo')[index];
                const blocker = document.querySelector('#node-blocker-node').getBoundingClientRect();
                const length = path.getTotalLength();
                const samples = Array.from({length: 101}, (_, index) => {
                    const point = path.getPointAtLength(length * index / 100);
                    const matrix = path.getScreenCTM();
                    return new DOMPoint(point.x, point.y).matrixTransform(matrix);
                });
                const hits = samples.filter(point => point.x > blocker.left + 2 && point.x < blocker.right - 2
                    && point.y > blocker.top + 2 && point.y < blocker.bottom - 2).length;
                return {hits, route: path.getAttribute('d'), blocker: blocker.toJSON()};
            }""", edge_index)
            assert routed_wire['hits'] == 0, routed_wire
            assert ' L ' in routed_wire['route'], routed_wire
            # Explicit Fit uses the canvas area left of an already-open drawer,
            # just like the automatic fit triggered when opening the drawer.
            page.locator('#add-tool').click()
            drawer = page.locator('#library')
            expect(drawer).to_be_visible()
            page.locator('#more-btn').click()
            page.locator('#settings').click()
            page.locator('#fit-menu').click()
            drawer_fit = page.evaluate("""() => {
                const canvas = document.querySelector('#canvas').getBoundingClientRect();
                const drawer = document.querySelector('#library').getBoundingClientRect();
                const nodes = [...document.querySelectorAll('.node')].map(node => node.getBoundingClientRect());
                const badNodes = [...document.querySelectorAll('.node')].map(node => {
                    const rect = node.getBoundingClientRect();
                    return {id: node.id, left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom};
                }).filter(rect => rect.left < canvas.left - 1 || rect.right > drawer.left - 8
                    || rect.top < canvas.top - 1 || rect.bottom > canvas.bottom + 1);
                return {
                    contained: badNodes.length === 0,
                    drawerVisible: drawer.width > 0 && drawer.left < innerWidth,
                    zoom: document.querySelector('#zoom-label').textContent,
                    worldTransform: document.querySelector('#world').style.transform,
                    activeDrawer: document.body.dataset.drawer,
                    canvas: {left: canvas.left, right: canvas.right, top: canvas.top, bottom: canvas.bottom},
                    drawer: {left: drawer.left, right: drawer.right},
                    badNodes,
                };
            }""")
            assert drawer_fit['drawerVisible'] and drawer_fit['contained'], (
                drawer_fit['activeDrawer'], drawer_fit['zoom'], drawer_fit['worldTransform'], drawer_fit['badNodes']
            )
            page.locator('#collapse-library').click()
            preview_image = page.locator('#node-' + source['id'] + ' .node-result img')
            expect(preview_image).to_be_visible()
            assert page.evaluate("""() => {
                const image = document.querySelector('.node-result img');
                return Number.parseFloat(getComputedStyle(image).maxHeight) <= 240;
            }""")
            output_wrap = page.locator('#node-' + source['id'] + ' .node-output-wrap')
            expect(output_wrap.locator('.node-output-cue')).to_be_visible()
            expect(output_wrap.locator('.node-output-cue')).to_contain_text('Scroll to explore')
            assert output_wrap.locator('.node-result').evaluate('el => el.scrollHeight > el.clientHeight')
            page.locator('#node-' + source['id'] + ' .node-expand').click()
            expect(page.locator('#result-dialog')).to_be_visible()
            result_geometry = page.locator('#result-dialog').evaluate("el => ({dialog: el.getBoundingClientRect().toJSON(), body: el.querySelector('#result-body').getBoundingClientRect().toJSON(), bodyScroll: el.querySelector('#result-body').scrollHeight})")
            assert result_geometry['dialog']['width'] >= page.evaluate('innerWidth') * .94, result_geometry
            assert 240 <= result_geometry['dialog']['height'] <= page.evaluate('innerHeight') * .94 + 1, result_geometry
            assert result_geometry['body']['height'] > 0 and result_geometry['dialog']['bottom'] - result_geometry['body']['bottom'] <= 2, result_geometry
            assert page.locator('#result-dialog .node-result').evaluate(
                "el => getComputedStyle(el).gridTemplateColumns.split(' ').length === 2"
            )
            assert page.locator('#result-dialog .node-result img').evaluate(
                "el => Number.parseFloat(getComputedStyle(el).maxHeight) <= innerHeight * .7 + 1"
            )
            page.locator('#result-close').click()
            page.set_viewport_size({'width': 701, 'height': 912})
            page.locator('#node-' + source['id'] + ' .node-expand').click()
            expect(page.locator('#result-dialog')).to_be_visible()
            assert page.locator('#result-dialog .node-result').evaluate(
                "el => getComputedStyle(el).display !== 'grid'"
            )
            page.locator('#result-close').click()
            page.set_viewport_size({'width': 1440, 'height': 900})
            node = page.locator('#node-' + target['id'])
            expect(node.locator('.group-empty-state,.node-run')).to_have_count(0)
            expect(node.locator('.node-open')).to_have_count(1)
            label = node.locator('.port.output .port-value').inner_text()
            assert label and label != 'not run'
            target['runtime'] = {'status': 'valid', 'ports': [{'type': 'list', 'summary': '3 values', 'text': 'builtins.list'}], 'outputs': []}
            page.reload(wait_until='domcontentloaded')
            node = page.locator('#node-' + target['id'])
            expect(node.locator('.group-empty-state')).to_have_count(0)
            expect(node.locator('.port.output .port-value')).to_have_text(label)
            target['runtime'] = {'status': 'idle', 'ports': [{'type': 'list', 'text': 'builtins.list'}], 'outputs': []}
            page.reload(wait_until='domcontentloaded')
            node = page.locator('#node-' + target['id'])
            expect(node.locator('.node-heading small')).to_have_count(0)
            expect(node.locator('.node-status')).to_have_count(0)
            expect(page.locator('#node-' + source['id'] + ' .node-status')).to_have_count(0)
            error_card = page.locator('#node-' + error_node['id'])
            expect(error_card.locator('.node-status')).to_have_text('error')
            # The state is painted on the block, not written next to the title:
            # an error colours the border, a calm block keeps the neutral one.
            calm_border = page.locator('#node-' + source['id']).evaluate('(el) => getComputedStyle(el).borderTopColor')
            assert error_card.evaluate('(el) => getComputedStyle(el).borderTopColor') != calm_border
            stale_card = page.locator('#node-' + stale_node['id'])
            expect(stale_card.locator('.node-status')).to_have_text('stale')
            assert stale_card.evaluate('(el) => getComputedStyle(el).backgroundImage') == 'none'
            assert stale_card.evaluate('(el) => getComputedStyle(el).borderTopColor') != calm_border
            expect(node.locator('.port.input .port-value')).to_have_text('(list)')
            expect(node.locator('.port.input .port-name').first).to_have_text('data')
            assert node.locator('.port.input .port-name').first.evaluate('(el) => el.scrollWidth <= el.clientWidth + 1')
            expect(page.locator('#node-' + source['id'] + ' .port.output .port-value')).to_have_text('list')
            value_label = page.locator('#node-' + source['id'] + ' .port.output .port-value').first
            assert value_label.get_attribute('title') == 'builtins.list'
            assert value_label.get_attribute('aria-label') == 'builtins.list'
            value_label.hover()
            assert value_label.evaluate("el => getComputedStyle(el, '::after').visibility") == 'visible'
            result_preview = page.locator('#node-' + source['id'] + ' .node-result')
            expect(result_preview).to_be_visible()
            assert page.locator('#node-' + source['id'] + ' .node-output-wrap').evaluate("el => getComputedStyle(el).maxHeight") == '200px'
            metric_cell = result_preview.locator('.table-view tbody td').nth(1)
            expect(metric_cell).to_have_text('Tok 0.2813 · PPL 7.7')
            assert metric_cell.evaluate("el => getComputedStyle(el).whiteSpace") == 'normal'
            assert metric_cell.get_attribute('title') == 'Tok 0.2813 · PPL 7.7'
            assert metric_cell.get_attribute('aria-label') == 'Tok 0.2813 · PPL 7.7'
            expect(result_preview.locator('.node-output-tools')).to_have_count(0)
            expect(result_preview.get_by_text('Output', exact=True)).to_have_count(0)
            expect(node.locator('.node-resize')).to_have_count(1)
            port_columns = page.locator('.node').first.locator('.port-row').first.evaluate("el => getComputedStyle(el).gridTemplateColumns.split(' ').map(parseFloat)")
            assert len(port_columns) == 2 and abs(port_columns[1] - port_columns[0]) <= 1, port_columns
            expect(page.locator('#edges .edge-halo')).to_have_count(len(state['edges']))
            page.keyboard.press('a')
            expect(page.locator('#library')).to_be_visible()
            expect(page.locator('#search')).to_have_value('')
            page.locator('#collapse-library').click()
            canvas_box = page.locator('#canvas').bounding_box()
            page.mouse.move(canvas_box['x'] + 24, canvas_box['y'] + 24)
            zoom_before_wheel = float(page.locator('#zoom-label').inner_text().removesuffix('%'))
            page.mouse.wheel(0, 1200)
            zoom_after_wheel = float(page.locator('#zoom-label').inner_text().removesuffix('%'))
            assert .8 <= zoom_after_wheel / zoom_before_wheel <= 1.2, (zoom_before_wheel, zoom_after_wheel)
            page.locator('#zoom-reset').evaluate('(el) => el.click()')
            zoom_before_drawer = page.locator('#zoom-label').inner_text()
            viewport_before_drawer = page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()")
            assert page.locator('.history-pill').is_visible()
            assert page.locator('.view-pill').count() == 0
            page.locator('#add-tool').click()
            expect(page.locator('#library')).to_be_visible()
            box = page.locator('#library').bounding_box()
            assert box['width'] == 340
            # The drawer rests on the bottom edge: 8px from the top, flush below.
            assert box['y'] == 8 and box['height'] == 892
            assert box['x'] + box['width'] == 1432
            page.wait_for_function("value => document.querySelector('#zoom-label').textContent !== value", arg=zoom_before_drawer)
            assert int(page.locator('#zoom-label').inner_text().removesuffix('%')) < int(zoom_before_drawer.removesuffix('%'))
            library_bounds = page.locator('.node').evaluate_all("nodes => nodes.map(n => { const r=n.getBoundingClientRect(); return {left:r.left,right:r.right,top:r.top,bottom:r.bottom}; })")
            assert all(b['left'] >= 0 and b['right'] <= box['x'] - 8 and b['top'] >= 0 and b['bottom'] <= 900 for b in library_bounds), library_bounds
            assert page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()") == viewport_before_drawer
            page.locator('#collapse-library').click()
            assert page.locator('#zoom-label').inner_text() == zoom_before_drawer
            assert page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()") == viewport_before_drawer
            page.locator('#more-btn').click()
            page.locator('#artifacts-action').click()
            expect(page.locator('.artifact-record')).to_contain_text('dataset')
            expect(page.locator('.artifact-record')).to_contain_text('1.5 KiB')
            expect(page.locator('.artifact-record .artifact-id')).to_have_text('a' * 12 + '…' + 'a' * 8)
            expect(page.locator('.artifact-record .artifact-id')).to_have_attribute('aria-label', 'Artifact ID ' + 'a' * 64)
            page.get_by_role('button', name='generate · 1 snapshots').click()
            page.get_by_role('button', name='Open snapshot generate').click()
            expect(page.locator('#result-dialog')).to_be_visible()
            expect(page.locator('#result-title')).to_contain_text('Snapshot')
            expect(page.locator('#result-title')).to_contain_text('1 output')
            expect(page.locator('#result-body')).to_contain_text('snapshot')
            state['revision'] += 1
            with page.expect_response('**/api/state'):
                pass
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(page.locator('#result-title')).to_contain_text('Snapshot', timeout=1000)
            expect(page.locator('#result-body')).to_contain_text('snapshot')
            summary = page.locator('#result-body .snapshot-comparison')
            expect(summary).to_contain_text('new12345', timeout=1000)
            expect(summary).to_contain_text('Code or settings changed')
            expect(summary).to_contain_text('Same upstream versions')
            expect(summary).to_contain_text('Displayed results changed')
            expect(summary).to_contain_text('-0.50 s')
            snapshot_geometry = page.locator('#result-dialog').evaluate("el => ({height: el.getBoundingClientRect().height, body: el.querySelector('#result-body').getBoundingClientRect().height})")
            assert snapshot_geometry['height'] < 500 and snapshot_geometry['body'] > 0, snapshot_geometry
            expect(page.locator('.artifact-snapshot')).to_contain_text('Run run-1234')
            page.locator('#result-close').click()
            expect(page.locator('.artifact-entry')).to_have_count(2)
            page.locator('#search').fill('RUN-12345678')
            expect(page.locator('.artifact-entry')).to_have_count(1)
            expect(page.locator('.artifact-snapshot')).to_contain_text('1.25s')
            assert page.locator('.artifact-snapshot').evaluate('el => el.scrollWidth <= el.clientWidth')
            page.locator('#search').fill('')
            page.locator('#collapse-library').click()
            assert page.locator('#zoom-label').inner_text() == zoom_before_drawer
            page.locator('#logs-btn').click()
            expect(page.locator('#terminal')).to_be_visible()
            page.wait_for_function("value => document.querySelector('#zoom-label').textContent !== value", arg=zoom_before_drawer)
            assert int(page.locator('#zoom-label').inner_text().removesuffix('%')) < int(zoom_before_drawer.removesuffix('%'))
            logs_box = page.locator('#terminal').bounding_box()
            assert logs_box['width'] == 340
            expect(page.locator('#log-text')).to_contain_text('Run started')
            expect(page.locator('#log-text')).to_contain_text('Verbose stream output')
            page.locator('#logs-filter-runs').click()
            expect(page.locator('#log-text')).not_to_contain_text('Verbose stream output')
            page.locator('#logs-filter-all').click()
            expect(page.locator('#log-text')).to_contain_text('Verbose stream output')
            page.locator('#logs-filter-events').click()
            expect(page.locator('#log-text')).to_contain_text('stdout')
            for outcome, ident in [('failed', 'bad12345'), ('interrupted', 'stop1234')]:
                row = page.locator('.log-row').filter(has_text=ident)
                expect(row).to_contain_text('Run ' + outcome)
                expect(row).not_to_contain_text('Run completed', timeout=1000)
                expect(row).to_have_attribute('data-outcome', 'failure' if outcome == 'failed' else 'other')
            expect(page.locator('#log-text')).not_to_contain_text('"kind"')
            expect(page.locator('#log-text')).to_contain_text('[generate] Block started')
            expect(page.locator('#log-text')).not_to_contain_text('Block started · Started')
            with page.expect_download() as download:
                page.locator('#logs-export').click()
            assert download.value.suggested_filename == 'graphimo-logs.json'
            page.locator('#close-term').click()
            assert page.locator('#zoom-label').inner_text() == zoom_before_drawer
            node.hover()
            zoom_before_code = page.locator('#zoom-label').inner_text()
            viewport_before_code = page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()")
            page.get_by_role('button', name='Open code for normalize').click()
            expect(page.locator('#inspector')).to_be_visible()
            page.wait_for_function("value => document.querySelector('#zoom-label').textContent !== value", arg=zoom_before_code)
            assert page.locator('.code-editor-shell.wrapped').count() == 1
            expect(page.locator('.code-wrap-toggle')).to_have_attribute('aria-pressed', 'true')
            page.locator('.code-wrap-toggle').click()
            expect(page.locator('.code-editor-shell.wrapped')).to_have_count(0)
            page.locator('.code-wrap-toggle').click()
            assert page.locator('.code-editor-shell.wrapped').count() == 1
            drawer_box = page.locator('#inspector').bounding_box()
            assert drawer_box['width'] == 340
            assert int(page.locator('#zoom-label').inner_text().removesuffix('%')) < int(zoom_before_code.removesuffix('%'))
            assert page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()") == viewport_before_code
            page.locator('#close-inspector').click()
            assert page.locator('#zoom-label').inner_text() == zoom_before_code
            assert page.evaluate("Object.entries(localStorage).filter(([key]) => key.startsWith('graphimo-viewport:')).sort()") == viewport_before_code
            page.locator('#add-tool').click()
            page.locator('[data-category="controls"]').click()
            controls_buttons = page.locator('#components .component')
            assert controls_buttons.count() >= 1
            assert controls_buttons.evaluate_all("items => items.every(item => item.scrollWidth <= item.clientWidth + 1)")
            slider = page.get_by_role('button', name='Place control · Slider')
            expect(slider).to_have_text('Slider')
            slider.click()
            expect(page.locator('#source-dialog')).not_to_be_visible()
            page.wait_for_timeout(250)
            assert [path for path, _ in edit_actions] == ['/api/edit/source', '/api/edit/add'], f'actions={edit_actions!r}, notice={page.locator("#notice").inner_text()!r}'
            assert 'def slider_' in edit_actions[0][1]['source']
            assert edit_actions[1][1]['function'].startswith('slider_')
            page.locator('#add-tool').click()
            page.locator('[data-category="presets"]').click()
            expect(page.locator('#components')).to_have_js_property('scrollTop', 0)
            expect(page.locator('.preset-card')).to_have_count(3)
            expect(page.locator('.preset-card').first).to_contain_text('LFW face recognition')
            expect(page.locator('.preset-card').first).to_contain_text('downloads LFW')
            expect(page.locator('.preset-card').nth(2)).to_contain_text('Text stats')
            drawer_zoom = page.locator('#zoom-label').inner_text()
            component_list = page.locator('#components')
            component_list.evaluate("el => { el.style.height = '100px'; el.style.flex = 'none'; }")
            assert component_list.evaluate('el => el.scrollHeight > el.clientHeight')
            bounds = component_list.bounding_box()
            page.mouse.move(bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2)
            page.mouse.wheel(0, 120)
            page.wait_for_timeout(80)
            assert component_list.evaluate('(el) => el.scrollTop') > 0, 'Library wheel should scroll its list'
            assert page.locator('#zoom-label').inner_text() == drawer_zoom, 'Library scrolling must not zoom the canvas'
            page.locator('#components').evaluate("el => { el.style.height = '60px'; el.style.flex = 'none'; el.scrollTop = 45; }")
            assert page.locator('#components').evaluate('(el) => el.scrollTop') > 0
            page.locator('[data-category="controls"]').click()
            page.locator('[data-category="presets"]').click()
            expect(page.locator('#components')).to_have_js_property('scrollTop', 0)
            expect(page.locator('#new-group')).to_be_hidden()
            page.locator('.preset-card summary').first.click()
            expect(page.locator('.preset-install').first).to_be_visible()
            preset_bounds = page.locator('#components').evaluate("""el => {
                el.scrollTop = el.scrollHeight;
                const last = el.lastElementChild.getBoundingClientRect();
                const footer = el.getBoundingClientRect();
                return {lastBottom: last.bottom, footerTop: footer.bottom};
            }""")
            assert preset_bounds['lastBottom'] <= preset_bounds['footerTop'] + 1, preset_bounds
            screenshot_dir = os.environ.get('GRAPHIMO_VISUAL_SCREENSHOTS')
            if screenshot_dir:
                page.screenshot(path=str(Path(screenshot_dir) / 'graphimo-rc5-light.png'))
            page.locator('#more-btn').click()
            page.locator('#settings').click()
            page.locator('#pref-theme').select_option('light')
            expect(page.locator('html')).to_have_attribute('data-theme', 'light')
            page.locator('#pref-theme').select_option('dark')
            page.locator('#close-settings').click()
            expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
            page.locator('#more-btn').click()
            with page.expect_download() as exported:
                page.locator('#export-python').click()
            assert exported.value.suggested_filename == 'graphimo-python-project.zip'
            if screenshot_dir:
                page.screenshot(path=str(Path(screenshot_dir) / 'graphimo-rc5-dark.png'))
            size_before = node.bounding_box()
            handle = node.locator('.node-resize')
            handle_box = handle.bounding_box()
            page.mouse.move(handle_box['x'] + handle_box['width']/2, handle_box['y'] + handle_box['height']/2)
            page.mouse.down()
            page.mouse.move(handle_box['x'] + handle_box['width']/2 + 24, handle_box['y'] + handle_box['height']/2 + 18, steps=2)
            live_size = node.evaluate("el => ({width: parseFloat(el.style.width), height: parseFloat(el.style.height)})")
            # Simulate the 650 ms state poll returning a changed server snapshot
            # while the pointer is still held. The active resize must retain its
            # local dimensions and pointer ownership until release.
            target['position']['width'] = size_before['width'] + 8
            target['position']['height'] = size_before['height'] + 8
            state['revision'] = state.get('revision', 0) + 1
            page.wait_for_timeout(800)
            after_poll = node.evaluate("el => ({width: parseFloat(el.style.width), height: parseFloat(el.style.height)})")
            assert abs(after_poll['width'] - live_size['width']) < 0.1, (live_size, after_poll)
            assert abs(after_poll['height'] - live_size['height']) < 0.1, (live_size, after_poll)
            page.mouse.move(handle_box['x'] + handle_box['width']/2 + 90, handle_box['y'] + handle_box['height']/2 + 65, steps=4)
            page.mouse.up()
            page.wait_for_timeout(150)
            assert len(layout_actions) == 1, layout_actions
            assert layout_actions[0]['width'] > size_before['width'] + 8
            assert layout_actions[0]['height'] > size_before['height'] + 8
            assert 'source' not in layout_actions[0]
            assert not errors, errors
        finally:
            browser.close()


def test_logs_show_helpful_empty_state(tmp_path):
    file = tmp_path / 'demo.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', file)
    project = Project(file)
    try:
        state = project.view()
    finally:
        project.close()
    state['logs'] = []

    def route_request(route):
        path = route.request.url.split('graphimo.invalid', 1)[-1].split('?', 1)[0]
        if path in ('/api/bootstrap', '/api/state'):
            data = {'/api/bootstrap': {'token': 'fixture'}, '/api/state': state}[path]
            route.fulfill(json=data)
        elif path == '/' or path.startswith('/assets/'):
            asset = WEB / ('index.html' if path == '/' else path.removeprefix('/assets/'))
            if asset.is_file():
                route.fulfill(body=asset.read_bytes(), content_type=mimetypes.guess_type(str(asset))[0] or 'application/octet-stream')
            else:
                route.fulfill(status=404, body='Not found')
        else:
            route.abort()

    with sync_playwright() as pw:
        binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            page.route('**/*', route_request)
            try:
                page.goto('https://graphimo.invalid/')
            except PlaywrightError as exc:
                if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(exc):
                    pytest.skip('Browser environment policy blocks offline navigation too.')
                raise
            page.locator('#logs-btn').click()
            expect(page.locator('#log-text')).to_have_text('No runs yet. Run a block to see its output here.')
        finally:
            browser.close()
