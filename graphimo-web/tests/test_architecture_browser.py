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
        [sys.executable, '-m', 'graphimo_core', str(project_file), '--port', str(port), '--no-browser'],
        cwd=ROOT, env=dict(os.environ, HOME=str(tmp_path)),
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
                expect(page.locator('#logs')).to_be_visible()
                expect(page.locator('.xterm-rows')).to_have_count(0)
                header = page.locator('#terminal .panel-heading').bounding_box()
                page.locator('#show-terminal').click()
                expect(page.locator('#logs')).to_be_hidden()
                assert header == page.locator('#terminal .panel-heading').bounding_box()
                expect(page.locator('.xterm-rows')).to_contain_text(re.compile(r'\S'), timeout=15000)
                page.keyboard.type('echo $((321+654))')
                page.keyboard.press('Enter')
                expect(page.locator('.xterm-rows')).to_contain_text('975', timeout=10000)
                page.locator('#close-term').click()
                page.locator('#logs-btn').click()
                expect(page.locator('#logs')).to_be_visible()
                page.locator('#show-terminal').click()
                expect(page.locator('.xterm-rows')).to_contain_text('975')
                page.locator('#close-term').click()

            runs = []
            page.on('request', lambda req: runs.append(req.url) if req.url.endswith('/api/run') else None)
            page.locator('#add-tool').click()
            expect(page.locator('.library-tabs button')).to_have_count(3)
            page.locator('[data-palette-entry="byhand.pytorch"]').click()
            frame = page.frame_locator('#addon-frame')
            layer = frame.locator('g.node[data-kind="DeltaLayer"]').first
            expect(layer).to_be_visible(timeout=45000)
            expect(frame.locator('.present-toggle')).to_have_count(0)
            expect(page.locator('#pres-start-btn')).to_be_hidden()
            frame.locator('.dots').first.click()
            expect(frame.get_by_role('button', name='Export SVG')).to_be_visible()
            frame.locator('.dots').first.click()
            page.keyboard.press('p')
            expect(frame.locator('body.presenting')).to_have_count(0)
            toggle = frame.get_by_role('button', name='Toggle model code')
            code = frame.locator('.split > .part').last
            toggle.click()
            expect(code).to_be_hidden()
            toggle.click()
            expect(code).to_be_visible()
            check_qwen_connections(frame)
            layer.hover()
            plus = layer.locator('[data-edge="DeltaLayer:Engram"]')
            expect(plus).to_have_css('opacity','1')
            for zoom in [False, True]:
                if zoom:
                    frame.get_by_role('button', name='Zoom in').click()
                    layer.hover()
                assert plus.evaluate('''plus => {
                    const p = plus.querySelector('circle').getBoundingClientRect();
                    const n = plus.parentElement.querySelector('.face').getBoundingClientRect();
                    const x = p.x + p.width/2, y = p.y + p.height/2;
                    return y > n.bottom && [...document.querySelectorAll('g.edge.data path')].some(path => {
                        const local = new DOMPoint(x,y).matrixTransform(path.getScreenCTM().inverse());
                        return path.isPointInStroke(local);
                    });
                }''')
            frame.locator('.pct').click()
            layer.hover()
            plus.click(timeout=4000)
            expect(frame.locator('select[aria-label="Insertion point"] option:checked')).to_contain_text('after DeltaLayer')
            frame.get_by_role('button',name='Close', exact=True).click()
            expect(frame.locator('body')).to_contain_text('import torch')
            for theme in ('dark', 'light'):
                page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
                background = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--surface').trim()")
                expect(frame.locator('html')).to_have_css('color-scheme', theme)
                assert frame.locator('html').evaluate("el => getComputedStyle(el).getPropertyValue('--surface').trim()") == background
            frame.locator('[data-id="layers"]').dblclick()
            frame.locator('g.node[data-id="mixer"]').dblclick()
            expect(frame.locator('g.node[data-id="layers-2"]')).to_contain_text(re.compile('DeltaLayer *× 3'))
            for label in ('SiLU', 'sigmoid', 'over m'):
                expect(frame.locator('svg.bl-drawing')).to_contain_text(label)
            output = frame.locator('g.node[data-id="output"]')
            assert output.bounding_box()['y'] < page.locator('#undo').bounding_box()['y']
            for theme in ('light', 'dark'):
                page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
                expect(frame.locator('html')).to_have_css('color-scheme', theme)
                page.screenshot(path=tmp_path / f'qwen-{theme}.png')
            page.locator('#model-back').click()
            meta = page.locator('.node[data-kind="meta"]')
            expect(meta.locator('.meta-caption')).to_have_text('PyTorch · MetaBlock')
            expect(meta.locator('.block-glyph')).to_be_visible()
            # Simulate the kernel having been cleared by an unrelated edit.
            def clear_runtime(route):
                response = route.fetch()
                state = response.json()
                for instance in state['instances']:
                    if instance['definition']['kind'] == 'meta':
                        instance['runtime'].update(status='stale', ports=[])
                route.fulfill(response=response, json=state)
            page.route('**/api/state', clear_runtime)
            page.reload()
            meta.hover()
            meta.locator('.node-open').click()
            expect(layer).to_be_visible()
            expect(frame.locator('.model-message')).to_contain_text('Bundled preview')
            expect(frame.locator('g.group-title[data-id="mixer"]')).to_be_visible()
            expect(frame.locator('g.node[data-id="layers-2"]')).to_be_visible()
            frame.locator('g.group-title[data-id="mixer"]').dblclick()
            frame.locator('g.group-title[data-id="layers"]').dblclick()
            page.wait_for_timeout(800)
            page.unroute('**/api/state', clear_runtime)
            assert not runs
            before = frame.locator('g.node').count()
            expect(frame.locator('g.node[data-kind="Linear"]')).to_have_count(0)
            expect(frame.locator('g.node[data-kind="ModuleList"]')).to_contain_text(re.compile('Group *× 9'))
            expect(frame.locator('.outputs')).to_be_hidden()
            layer.dblclick()
            expect(page.locator('#undo')).to_be_enabled()
            assert frame.locator('g.node').count() > before
            page.locator('#undo').click()
            expect(frame.locator('g.node')).to_have_count(before)
            page.locator('#redo').click()
            assert frame.locator('g.node').count() > before
            picker = frame.get_by_role('combobox', name='Inspect module')
            frame.locator('g.node[data-id="sublayer"]').dblclick()
            expect(picker).to_have_value('')
            expect(frame.locator('g.node[data-id="mixer"]')).to_have_count(1)
            expect(frame.locator('g.group-title[data-id="sublayer"]')).to_have_count(1)
            frame.locator('[data-kind="DeltaNet"]').dblclick()
            expect(frame.locator('.step-region')).to_have_count(1)
            expect(frame.locator('svg.bl-drawing')).to_contain_text('× 4096')
            expect(frame.locator('[data-module="out_linear"]')).to_have_count(1)
            picker.select_option('Attention')
            expect(frame.locator('[data-kind="einsum"]')).to_have_count(2)
            frame.locator('[data-module="kp_linear"]').click()
            expect(frame.locator('.bh-code .sel')).to_contain_text('self.kp_linear(x)')
            frame.locator('[data-kind="Indexer"]').dblclick()
            expect(picker).to_have_value('Attention')
            expect(frame.locator('g.group-title[data-kind="Indexer"]')).to_have_count(1)
            picker.select_option('MoE')
            expect(frame.locator('[data-kind="softmax"]')).to_have_count(1)
            frame.locator('[data-kind="MLP"]').dblclick()
            expect(frame.locator('[data-kind="Linear"]')).to_have_count(5)
            picker.select_option('')
            expect(frame.locator('.step-region')).to_have_count(1)
            page.set_viewport_size({'width':624,'height':822})
            for selector in ('.history-pill','.dock','.utility-pill'):
                box = page.locator(selector).bounding_box()
                assert abs(box['y'] + box['height'] - 822) < 1
            toolbar = frame.locator('.scope-tools').bounding_box()
            arrows = page.locator('.history-pill').bounding_box()
            assert toolbar['x'] >= arrows['x'] + arrows['width']
            assert toolbar['x'] + toolbar['width'] <= page.locator('.dock').bounding_box()['x']
            assert abs(toolbar['y'] + toolbar['height'] - 822) <= 1
            frame.get_by_role('button', name='Expand all').click()
            expect(picker).to_have_value('')
            expect(frame.locator('.step-region')).to_have_count(4)
            expect(frame.locator('g.group-title[data-kind="Indexer"]')).to_have_count(2)
            expect(frame.locator('g.group-title[data-kind="MLP"]')).to_have_count(6)
            frame.get_by_role('button', name='Collapse all').click()
            expect(frame.locator('.inline-detail')).to_have_count(0)
            page.set_viewport_size({'width':747,'height':822})
            expect(layer).to_be_visible()
            assert not runs
            expect(page.locator('#model-logs')).to_have_count(0)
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
            expect(layer).to_be_visible(timeout=45000)
            expect(frame.locator('[data-pane="1"] button')).to_have_count(0)
            source = frame.locator('.model-source')
            tiny = 'import torch\ndef build_model():\n    return torch.nn.Sequential(torch.nn.Linear(3, 2), torch.nn.Sigmoid(), torch.nn.ReLU(), torch.nn.GELU())\n'
            source.fill(tiny)
            expect(frame.locator('.curve')).to_have_count(3, timeout=45000)
            assert len(runs) == 1
            page.route('**/api/state', clear_runtime)
            source.fill(tiny + 'invalid(')
            source.evaluate('el => el.setSelectionRange(3, 7)')
            page.reload()
            expect(source).to_have_value(tiny + 'invalid(')
            expect(frame.locator('.model-message')).to_contain_text('Recovered draft')
            assert source.evaluate('el => [el.selectionStart, el.selectionEnd]') == [3, 7]
            assert len(runs) == 1
            source.fill(tiny)
            model_url = page.url
            page.reload()
            expect(page.locator('#architecture')).to_be_visible()
            expect(source).to_have_value(tiny)
            assert page.url == model_url
            for index in range(2):
                source.evaluate("""(el, index) => {
                    const position = Object.keys(localStorage).find(k => k.startsWith('byhand:position:'));
                    localStorage.setItem(position.replace(':position:', ':draft:'),
                        JSON.stringify({file:'older', text:'draft ' + index}));
                }""", index)
                page.reload()
                expect(source).to_have_value(tiny)
                expect(frame.locator('a[download^="draft"]')).to_have_count(index + 1)
            page.reload()
            expect(source).to_have_value(tiny)
            expect(frame.locator('a[download^="draft"]')).to_have_count(2)
            assert len(runs) == 1
            page.locator('#model-back').click()
            card.hover()
            card.locator('.node-open').click()
            expect(source).to_have_value(tiny)
            expect(frame.locator('.model-message')).to_contain_text('Last build')
            page.wait_for_timeout(800)
            assert len(runs) == 1
            page.unroute('**/api/state', clear_runtime)
            import importlib.util
            if importlib.util.find_spec('torch'):
                expect(frame.locator('.model-message')).to_contain_text('8 parameters', timeout=45000)
                expect(frame.locator('.neuron')).to_have_count(5)  # 3 inputs + 2 outputs
                page.locator('#add-tool').click()
                frame.get_by_role('searchbox').fill('Linear')
                frame.get_by_label('Arguments').fill('2, 4')
                frame.get_by_role('button', name='Add Linear').click()
                expect(frame.locator('.model-message')).to_contain_text('20 parameters', timeout=45000)
                expect(frame.locator('.neuron')).to_have_count(11)
                assert 'torch.nn.Linear(2, 4)' in source.input_value()
                page.locator('#add-tool').click()
                expect(frame.locator('.layer-list')).to_contain_text('Linear(2, 4)')
                frame.get_by_role('searchbox').fill('Linear')
                frame.locator('.layer-list button').filter(has_text='Linear(2, 4)').first.click()
                frame.get_by_role('button', name='Share copy').click()
                expect(frame.locator('.layer-picker small[role=status]')).to_have_text('Shared a copy in Personal')
                assert len(list((tmp_path / '.graphimo/library/byhand.pytorch').glob('*.json'))) == 1
                frame.get_by_role('button', name='Close', exact=True).click()
                frame.locator('g.node[data-kind="Sigmoid"]').click()
                page.keyboard.press('Delete')
                expect(source).not_to_have_value(re.compile('.*Sigmoid', re.S), timeout=6000)
                expect(frame.locator('svg.bl-drawing')).to_be_visible()
                expect(frame.locator('.curve')).to_have_count(2, timeout=45000)
                source.fill('''import torch
from torch import nn

class Mixer(nn.Module):
    def __init__(self):
        super().__init__()
        self.norm = nn.LayerNorm(128)
        self.down = nn.Linear(128, 32)
        self.up = nn.Linear(32, 128)

    def forward(self, x):
        z = self.norm(x)
        gate = self.down(z)
        gate = self.up(torch.nn.functional.silu(gate))
        return z * gate.sigmoid()

def build_model():
    return nn.Sequential(Mixer(), nn.GELU())
''')
                mixer = frame.locator('g.node[data-kind="Mixer"]')
                expect(mixer).to_be_visible(timeout=45000)
                mixer.dblclick()
                expect(frame.locator('g.bare-plot')).to_have_count(3)
                expect(frame.locator('g.bare-shape')).to_have_count(2)
                expect(frame.locator('.reference').first).to_be_visible()
                expect(frame.locator('[data-module="0.down"]')).to_contain_text('128 → 32')
                frame.locator('[data-module="0.up"]').click()
                expect(frame.locator('.bh-code .sel').first).to_contain_text('self.up =')
                expect(frame.locator('.bh-code .sel').last).to_contain_text('self.up(torch')
                page.screenshot(path=tmp_path / 'custom-mixer.png')
                frame.locator('g.group-title').dblclick()
                expect(mixer).to_be_visible()
            page.locator('#model-back').click()
            expect(card).to_be_visible()
            page.locator('#add-tool').click()
            page.locator('[data-palette-entry="byhand.pytorch:Sequential"]').click()
            expect(frame.locator('.model-message')).to_contain_text('50 parameters', timeout=45000)
            expect(frame.locator('[data-kind="Linear"]')).to_have_count(2)
            expect(frame.locator('.curve')).to_have_count(1)
            assert not frame.locator('script[src="data/model.js"]').count()
            frame.locator('[data-insert-after="0"]').click()
            expect(frame.get_by_label('Insertion point')).to_have_value('2')
            frame.get_by_role('searchbox').fill('ReLU')
            frame.get_by_role('button', name='Add ReLU', exact=True).click()
            expect(frame.locator('[data-kind="ReLU"]')).to_have_count(1, timeout=30000)
            code = frame.locator('.model-source').input_value()
            assert code.index('Linear(3, 8)') < code.index('ReLU()') < code.index('GELU()')
            page.locator('#model-back').click()
            seq = page.locator('.node[data-kind="meta"]').filter(has=page.locator('.node-heading strong', has_text='Sequential'))
            expect(seq.locator('.architecture-mini')).to_be_visible(timeout=15000)
            labels = seq.locator('.architecture-mini text').all_text_contents()
            assert labels.count('Linear') == 2 and 'ReLU' in labels and 'GELU' in labels, labels
            seq.locator('.meta-preview').click()
            expect(page.frame_locator('#addon-frame').locator('[data-kind="ReLU"]')).to_have_count(1, timeout=30000)
            assert errors == [], errors
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_expanded_model_can_scroll_back_to_input():
    viewer = ROOT / 'graphimo_core/addons/pytorch/web/index.html'
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium'))
        page = browser.new_page(viewport={'width': 747, 'height': 822})
        page.goto(viewer.as_uri() + '?code=pytorch&einsum=no&sizes=0.50,0.50')
        page.evaluate("""() => {
            const nodes = [
                {name:'x',kind:'Input',inputs:[]},
                {name:'stack',kind:'Stack',inputs:[0]},
                {name:'output',kind:'Output',inputs:[1]},
                {name:'stack.inner',kind:'Inner',inputs:[],parent:1}
            ];
            for (let i=0;i<30;i++) nodes.push({
                name:'layer'+i,kind:'Linear',widths:[32,64],parent:3,inputs:i?[3+i]:[]
            });
            window.setArchitecture({nodes,curves:{},mode:'overview'},'');
        }""")
        page.locator('[data-kind="Stack"]').dblclick()
        page.locator('[data-kind="Inner"]').dblclick()
        for _ in range(4):
            page.get_by_role('button', name='Zoom in').click()
        canvas = page.locator('.bh-diagram .canvas')
        canvas.evaluate('el => el.scrollTop = el.scrollHeight')
        assert canvas.evaluate('el => el.scrollTop') > 0
        canvas.hover()
        page.mouse.wheel(0, -10000)
        page.wait_for_function("document.querySelector('.canvas').scrollTop === 0")
        top = canvas.bounding_box()['y']
        entry = page.locator('[data-kind="Input"]')
        assert entry.bounding_box()['y'] >= top
        page.keyboard.press('ArrowDown')
        assert canvas.evaluate('el => el.scrollTop') > 0
        page.keyboard.press('ArrowUp')
        assert canvas.evaluate('el => el.scrollTop') == 0
        page.mouse.move(150, 400)
        page.mouse.down()
        page.mouse.move(150, 180, steps=4)
        page.mouse.up()
        assert canvas.evaluate('el => el.scrollTop') > 100
        page.keyboard.press('0')
        assert entry.bounding_box()['y'] >= top
        assert page.locator('[data-kind="Output"]').bounding_box()['y'] < top + 822
        browser.close()


def test_presentation_mode_focuses_the_diagram():
    viewer = ROOT / 'graphimo_core/addons/pytorch/web/index.html'
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium'))
        page = browser.new_page(viewport={'width': 1280, 'height': 860})
        page.goto(viewer.as_uri() + '?code=pytorch&einsum=no')
        page.evaluate("""() => {
            const nodes = [
                {name:'x', kind:'Input', inputs:[]},
                {name:'conv', kind:'Conv2d', detail:'1 → 4 · kernel 3', inputs:[0]},
                {name:'output', kind:'Output', inputs:[1]},
            ];
            window.setArchitecture({nodes, curves:{}, mode:'flow'}, '');
        }""")
        code = page.locator('.split > .part').last
        expect(code).to_be_visible()
        page.get_by_role('button', name='Present', exact=True).click()
        expect(page.locator('body')).to_have_class(re.compile('presenting'))
        expect(code).to_be_hidden()
        expect(page.get_by_role('button', name='Exit presentation', exact=True)).to_be_visible()
        expect(page.get_by_role('button', name='Zoom in', exact=True)).to_be_visible()
        page.keyboard.press('p')
        expect(code).to_be_visible()
        page.goto(viewer.as_uri() + '?code=pytorch&present=1')
        expect(page.locator('body')).to_have_class(re.compile('presenting'))
        expect(page.locator('.split > .part').last).to_be_hidden()
        browser.close()


def test_presentation_export_is_standalone(tmp_path):
    viewer = ROOT / 'graphimo_core/addons/pytorch/web/index.html'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, '-m', 'http.server', str(port), '--bind', '127.0.0.1', '--directory', str(viewer.parent)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    url = f'http://127.0.0.1:{port}/index.html?code=pytorch&einsum=no'
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail('Static viewer server did not start')
        with sync_playwright() as pw:
            binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
            try:
                page = browser.new_page(viewport={'width': 1280, 'height': 860}, accept_downloads=True)
                page.goto(url)
                page.evaluate("""() => {
                    const nodes = [
                        {name:'x', kind:'Input', inputs:[]},
                        {name:'conv', kind:'Conv2d', detail:'1 → 4 · kernel 3', inputs:[0]},
                        {name:'act', kind:'GELU', inputs:[1]},
                        {name:'output', kind:'Output', inputs:[0, 1, 2]},
                        {name:'conv.inner', kind:'Linear', widths:[4, 4], parent:1, inputs:[]},
                    ];
                    window.setArchitecture({nodes, curves:{}, mode:'flow'}, '');
                }""")
                expect(page.locator('.fold-indicator')).to_have_count(1)
                page.get_by_role('button', name='Present', exact=True).click()
                page.locator('[data-id="n1"]').click()
                with page.expect_download() as svg_download:
                    page.get_by_role('button', name='Export SVG', exact=True).click()
                svg_path = tmp_path / 'architecture.svg'
                svg_download.value.save_as(str(svg_path))
                expect(page.locator('.export-status')).to_contain_text('SVG downloaded')
                exported = svg_path.read_text(encoding='utf-8')
                assert exported.startswith('<?xml version="1.0" encoding="UTF-8"?>')
                assert 'data:font/woff2;base64,' in exported
                assert '1 in · 2 out' in exported
                assert 'reference-label' in exported
                assert 'from x [0]' in exported
                assert 'insert-layer' not in exported
                assert 'fold-indicator' not in exported
                assert 'has-selection' not in exported
                assert 'opacity: 0.14' not in exported

                standalone = browser.new_page()
                standalone.goto(svg_path.as_uri())
                expect(standalone.locator('svg')).to_be_visible()
                assert standalone.locator('svg').evaluate('el => el.getBoundingClientRect().width') > 0
                standalone.close()

                with page.expect_download() as png_download:
                    page.get_by_role('button', name='Export PNG', exact=True).click()
                png_path = tmp_path / 'architecture.png'
                png_download.value.save_as(str(png_path))
                expect(page.locator('.export-status')).to_contain_text('PNG downloaded')
                data = png_path.read_bytes()
                assert data.startswith(b'\x89PNG\r\n\x1a\n')
                assert int.from_bytes(data[16:20], 'big') > 0
                assert int.from_bytes(data[20:24], 'big') > 0
                image = browser.new_page()
                image.goto(png_path.as_uri())
                expect(image.locator('img')).to_be_visible()
                assert image.locator('img').evaluate('el => el.naturalWidth') > 0
                image.close()
            finally:
                browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_live_skip_connections_use_side_ports():
    viewer = ROOT / 'graphimo_core/addons/pytorch/web/index.html'
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium'))
        page = browser.new_page(viewport={'width': 747, 'height': 822})
        page.goto(viewer.as_uri() + '?layout=column')
        page.evaluate("""() => {
            const nodes = [
                {name:'x', kind:'Input', inputs:[]},
                {name:'conv', kind:'Conv2d', detail:'1 → 4 · kernel 3', inputs:[0]},
                {name:'act', kind:'GELU', inputs:[1]},
                {name:'output', kind:'Output', inputs:[0, 1, 2]},
            ];
            window.setArchitecture({nodes, curves:{}, mode:'flow'}, '');
        }""")
        expect(page.locator('.live-edges .wire.skip')).to_have_count(2)
        paths = page.locator('.live-edges .wire.skip').evaluate_all(
            'paths => paths.map(path => path.getAttribute("d"))')
        assert paths[0].startswith('M-'), paths
        assert not paths[1].startswith('M-'), paths
        assert all('H' in path and 'Q' in path and 'C' not in path for path in paths)
        arrows = page.locator('.live-edges .arrow[transform]')
        expect(arrows).to_have_count(2)
        assert all('rotate(' in (arrows.nth(i).get_attribute('transform') or '') for i in range(2))
        direct = page.locator('.live-edges .wire:not(.skip)')
        expect(direct).to_have_count(3)
        assert all((direct.nth(i).get_attribute('d') or '').startswith('M0 ') for i in range(3))
        expect(page.locator('[data-id="n1"] .arity')).to_have_text('1 in · 2 out')
        expect(page.locator('[data-id="n2"] .arity')).to_have_text('1 in · 1 out')
        skip = page.locator('.live-edges .wire.skip')
        assert skip.evaluate_all('paths => paths.map(path => path.dataset.input)') == ['0', '1']
        assert skip.locator('title').all_text_contents() == [
            'x → output · input 0', 'conv → output · input 1',
        ]
        page.locator('[data-id="n1"]').click()
        expect(page.locator('svg.bl-drawing')).to_have_class(re.compile('has-selection'))
        expect(page.locator('.live-edges .wire.connected')).to_have_count(3)
        expect(page.locator('.live-edges .arrow.connected')).to_have_count(3)
        expect(page.locator('.live-edges .wire.connected').first).to_have_css('opacity', '1')
        expect(page.locator('.live-edges .wire:not(.connected)').first).to_have_css('opacity', '0.14')
        browser.close()


def assert_manhattan_paths(paths):
    for path in paths:
        tokens = re.findall(r'[A-Za-z]|-?\d+(?:\.\d+)?', path)
        index = 0
        current = None
        while index < len(tokens):
            command = tokens[index]
            index += 1
            assert command in {'M', 'L', 'Q'}, (path, command)
            if command in {'M', 'L'}:
                x, y = map(float, tokens[index:index + 2])
                index += 2
                if command == 'L':
                    assert current is not None
                    assert x == current[0] or y == current[1], (path, current, (x, y))
                current = (x, y)
            else:
                cx, cy, x, y = map(float, tokens[index:index + 4])
                index += 4
                assert current is not None
                assert cx == current[0] or cy == current[1], (path, current, (cx, cy))
                assert x == cx or y == cy, (path, (cx, cy), (x, y))
                current = (x, y)
        assert current is not None


def assert_clean_wires(page):
    audit = page.locator('svg.bl-drawing').evaluate('''svg => {
        const wires = [...svg.querySelectorAll('.live-edges .wire')].map(path => {
            const length=path.getTotalLength(), matrix=path.getScreenCTM(), points=[];
            for (let step=0; step<=40; step++) {
                const point=path.getPointAtLength(length * step / 40).matrixTransform(matrix);
                points.push({x:point.x, y:point.y});
            }
            return {path, points, name:`${path.dataset.from}->${path.dataset.to}[${path.dataset.input}]`};
        });
        const distance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
        const orient=(a,b,c)=>(b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x);
        const intersects=(a,b,c,d)=>orient(a,b,c)*orient(a,b,d)<0 && orient(c,d,a)*orient(c,d,b)<0;
        const overlaps=[], crossings=[];
        for (let i=0; i<wires.length; i++) for (let j=i+1; j<wires.length; j++) {
            const a=wires[i], b=wires[j];
            let closest=Infinity, crossed=false;
            for (const p of a.points) for (const q of b.points) closest=Math.min(closest,distance(p,q));
            for (let x=0; x<a.points.length-1 && !crossed; x++)
                for (let y=0; y<b.points.length-1 && !crossed; y++)
                    if (intersects(a.points[x],a.points[x+1],b.points[y],b.points[y+1])) crossed=true;
            if (closest < 1.5) overlaps.push([a.name,b.name]);
            if (crossed) crossings.push([a.name,b.name]);
        }
        const labels=[...svg.querySelectorAll('.reference-label')].map(label=>({text:label.textContent,rect:label.getBoundingClientRect()}));
        const labelOverlaps=[], labelWireHits=[];
        for (let i=0; i<labels.length; i++) {
            for (let j=i+1; j<labels.length; j++) {
                const a=labels[i].rect, b=labels[j].rect;
                if (a.left<b.right && a.right>b.left && a.top<b.bottom && a.bottom>b.top)
                    labelOverlaps.push([labels[i].text,labels[j].text]);
            }
            for (const wire of wires) {
                const r=labels[i].rect;
                if (wire.points.some(p=>p.x>r.left && p.x<r.right && p.y>r.top && p.y<r.bottom)) {
                    labelWireHits.push([labels[i].text,wire.name]);
                    break;
                }
            }
        }
        const detachedArrows=[];
        for (const wire of wires) {
            const arrow=wire.path.nextElementSibling;
            if (!arrow?.classList.contains('arrow')) continue;
            const end=wire.path.getPointAtLength(wire.path.getTotalLength()).matrixTransform(wire.path.getScreenCTM());
            const tip=new DOMPoint(0,0).matrixTransform(arrow.getScreenCTM());
            if (distance(end,tip)>1) detachedArrows.push(wire.name);
        }
        return {overlaps,crossings,labelOverlaps,labelWireHits,detachedArrows};
    }''')
    assert audit == {key: [] for key in ('overlaps', 'crossings', 'labelOverlaps', 'labelWireHits', 'detachedArrows')}, audit


def test_layered_layout_flows_top_down_and_separates_jepa_branches():
    viewer = ROOT / 'graphimo_core/addons/pytorch/web/index.html'
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium'))
        page = browser.new_page(viewport={'width': 1280, 'height': 860})
        page.goto(viewer.as_uri())
        page.evaluate("""() => {
            const nodes = [
                {name:'xa', kind:'Input', inputs:[]},
                {name:'xb', kind:'Input', inputs:[]},
                {name:'coord', kind:'Input', inputs:[]},
                {name:'encode_a', title:'encode_a', kind:'encode', inputs:[0, 2]},
                {name:'encode_b', title:'encode_b', kind:'encode', inputs:[1, 2]},
                {name:'xcorr_a', title:'_xcorr', kind:'_xcorr', inputs:[3, 4]},
                {name:'xcorr_b', title:'_xcorr', kind:'_xcorr', inputs:[3, 4]},
                {name:'pred_z', kind:'Sequential', inputs:[3]},
                {name:'sub', kind:'sub', inputs:[4, 3]},
                {name:'head_cov', kind:'Sequential', inputs:[3]},
                {name:'add', kind:'+', inputs:[3, 7]},
                {name:'cat', kind:'cat', inputs:[5, 6, 8]},
                {name:'head_delta', kind:'Sequential', inputs:[11]},
                {name:'output', kind:'Output', inputs:[12, 9, 3, 4, 10]},
                {name:'inner_a', kind:'Input', inputs:[], parent:3},
                {name:'inner_b', kind:'Input', inputs:[], parent:3},
                {name:'stem', kind:'Conv3d', inputs:[14], parent:3},
                {name:'pool_a', kind:'AvgPool3d', inputs:[16], parent:3},
                {name:'pool_b', kind:'AdaptiveAvgPool3d', inputs:[16], parent:3},
                {name:'flat_a', kind:'flatten', inputs:[17], parent:3},
                {name:'flat_b', kind:'flatten', inputs:[18], parent:3},
                {name:'inner_cat', kind:'cat', inputs:[19, 20], parent:3},
                {name:'proj', kind:'Linear', widths:[32, 48], inputs:[21], parent:3},
                {name:'inner_output', kind:'Output', inputs:[22], parent:3},
            ];
            window.setArchitecture({nodes, curves:{}, mode:'overview'}, '');
        }""")
        expect(page.locator('g.node[data-id]')).to_have_count(14)
        expect(page.locator('.live-edges .wire')).to_have_count(15)
        expect(page.locator('.reference')).to_have_count(16)
        paths = page.locator('.live-edges .wire').evaluate_all(
            'paths => paths.map(path => path.getAttribute("d"))')
        assert_manhattan_paths(paths)

        centers = page.locator('svg.bl-drawing').evaluate('''svg => {
            const result = {};
            for (const node of svg.querySelectorAll('g.node[data-id]')) {
                const r = node.getBoundingClientRect();
                result[node.dataset.id] = {x:r.x + r.width/2, y:r.y + r.height/2};
            }
            return result;
        }''')
        for row in (('n0', 'n1', 'n2'), ('n3', 'n4'), ('n5', 'n6', 'n7', 'n8', 'n9')):
            assert max(centers[id]['y'] for id in row) - min(centers[id]['y'] for id in row) < 1
        assert centers['n3']['x'] != centers['n4']['x']
        assert len({centers[f'n{i}']['x'] for i in range(5, 10)}) == 5
        assert centers['n0']['y'] < centers['n3']['y'] < centers['n5']['y'] < centers['n13']['y']

        overlaps = page.locator('svg.bl-drawing').evaluate('''svg => {
            const boxes = [...svg.querySelectorAll('g.node[data-id]')].map(node => ({
                id:node.dataset.id, rect:node.getBoundingClientRect(),
            }));
            const result = [];
            for (let i=0; i<boxes.length; i++) for (let j=i+1; j<boxes.length; j++) {
                const a=boxes[i], b=boxes[j], ar=a.rect, br=b.rect;
                if (ar.left < br.right && ar.right > br.left && ar.top < br.bottom && ar.bottom > br.top)
                    result.push([a.id, b.id]);
            }
            return result;
        }''')
        assert overlaps == []

        labels = page.locator('.connector-label')
        expect(labels).to_have_count(16)
        label_texts = page.locator('.reference title, .live-edges .wire title').all_text_contents()
        inputs = [[], [], [], [0, 2], [1, 2], [3, 4], [3, 4], [3], [4, 3], [3],
                  [3, 7], [5, 6, 8], [11], [12, 9, 3, 4, 10]]
        expected = sorted([f'n{src}', f'n{i}', str(port)] for i, sources in enumerate(inputs)
                          for port, src in enumerate(sources))
        for end in ('send', 'receive'):
            links = page.locator(f'.live-edges .wire, .reference.{end}').evaluate_all(
                'els => els.map(({dataset:d}) => [d.from, d.to, d.input])')
            assert sorted(links) == expected
        codes = labels.all_text_contents()
        assert len(set(codes)) == 8 and all(codes.count(c) == 2 for c in codes)
        strip = page.locator('.op-strip').first
        strip.hover()
        expect(page.locator('.link-readout')).to_contain_text(strip.locator('title').text_content())
        routes = page.locator('.trace-route path:last-child')
        expect(routes).to_have_count(len(set(codes)))
        assert_manhattan_paths(routes.evaluate_all('paths => paths.map(p => p.getAttribute("d"))'))
        for label in page.locator('.reference.send .connector-label').all():
            label.hover()
            active = page.locator('.trace-route.traced')
            expect(active).to_have_count(1)
            expect(active).to_have_attribute('data-code', label.text_content())
            assert active.locator('path').last.evaluate('''path => {
                const boxes = [...path.ownerSVGElement.querySelectorAll('g.node')].map(n => n.getBoundingClientRect());
                const length = path.getTotalLength(), matrix = path.getScreenCTM();
                for (let d=0; d<length; d+=2) {
                    const {x,y} = path.getPointAtLength(d).matrixTransform(matrix);
                    if (boxes.some(r => x>r.left && x<r.right && y>r.top && y<r.bottom)) return false;
                }
                return true;
            }''')
        labels.first.hover()
        expect(page.locator('.reference.traced')).to_have_count(2)
        expect(page.locator('.node.endpoint')).to_have_count(2)
        expect(page.locator('.link-readout')).to_contain_text('input')
        page.mouse.move(0, 0)
        assert any('→ _xcorr · n5' in text for text in label_texts)
        assert any('→ _xcorr · n6' in text for text in label_texts)
        target_ports = labels.evaluate_all(
            "labels => labels.filter(label => label.parentElement.classList.contains('receive') && " +
            "label.parentElement.dataset.to === 'n13')" +
            ".map(label => [Number(label.getAttribute('x')), Number(label.getAttribute('y'))])")
        assert len(target_ports) == 4
        assert len({tuple(port) for port in target_ports}) == 4
        assert len({port[1] for port in target_ports}) == 4
        assert_clean_wires(page)

        page.locator('[data-id="n3"]').click()
        connected = page.locator('.reference.connected').evaluate_all(
            'refs => refs.map(ref => [ref.dataset.from, ref.dataset.to])')
        assert connected and all('n3' in endpoints for endpoints in connected)
        unrelated = page.locator('.reference:not(.connected)').first
        expect(unrelated).to_have_css('opacity', '0.14')
        unrelated.focus()
        expect(page.locator('.trace-route.traced')).to_have_count(1)
        expect(page.locator('.reference.traced')).to_have_count(2)
        expect(unrelated).to_have_css('opacity', '1')
        unrelated.blur()
        expect(unrelated).to_have_css('opacity', '0.14')

        # Expanded groups must not sit on any direct wire.
        page.locator('g.node[data-id="n3"]').dblclick()
        expect(page.locator('g.group-title[data-id="n3"]')).to_be_visible()
        crossings = page.locator('svg.bl-drawing').evaluate('''svg => {
            const nodes = [...svg.querySelectorAll('g.node[data-id]')].map(node => ({
                id:node.dataset.id, rect:node.getBoundingClientRect(),
            }));
            const hits = [];
            for (const path of svg.querySelectorAll('.live-edges .wire')) {
                const length = path.getTotalLength(), matrix = path.getScreenCTM();
                for (let step=0; step<=80; step++) {
                    const point = path.getPointAtLength(length * step / 80).matrixTransform(matrix);
                    for (const node of nodes) {
                        if (node.id === path.dataset.from || node.id === path.dataset.to) continue;
                        const r = node.rect;
                        if (point.x > r.left + 1 && point.x < r.right - 1 &&
                            point.y > r.top + 1 && point.y < r.bottom - 1) {
                            hits.push({from:path.dataset.from, to:path.dataset.to, node:node.id});
                            step = 81;
                            break;
                        }
                    }
                }
            }
            return hits;
        }''')
        assert crossings == []
        expanded_paths = page.locator('.live-edges .wire').evaluate_all(
            'paths => paths.map(path => path.getAttribute("d"))')
        assert_manhattan_paths(expanded_paths)
        assert_clean_wires(page)

        # Auto layout keeps a real chain in the compact vertical representation.
        page.evaluate("""() => {
            const nodes = [
                {name:'x', kind:'Input', inputs:[]},
                {name:'conv', kind:'Conv2d', inputs:[0]},
                {name:'act', kind:'GELU', inputs:[1]},
                {name:'output', kind:'Output', inputs:[2]},
            ];
            window.setArchitecture({nodes, curves:{}, mode:'flow'}, '');
        }""")
        expect(page.locator('.connector-label')).to_have_count(0)
        chain = page.locator('g.node[data-id]').evaluate_all(
            "nodes => nodes.map(node => { const r=node.getBoundingClientRect(); " +
            "return [r.x + r.width/2, r.y + r.height/2]; })")
        chain_x = [point[0] for point in chain]
        chain_y = [point[1] for point in chain]
        assert max(chain_x) - min(chain_x) < 1
        assert all(upper < lower for upper, lower in zip(chain_y, chain_y[1:]))
        browser.close()


def check_qwen_connections(frame):
    svg = frame.locator('svg.bl-drawing')
    missing = svg.evaluate('''svg => {
        const {blocks, states} = window.BYHAND_MODEL;
        const expected = [...svg.querySelectorAll('[data-edge]')].map(e=>e.dataset.edge);
        if (new Set(expected).size !== 13 || expected.length !== 13 || Object.keys(states).length !== 128)
            throw Error('Incomplete Qwen connection matrix');
        const failures = [];
        for (const mask of Object.keys(states)) {
            window.architecture.restore({open:blocks.filter((_,i)=>mask[i]==='1'),x:0,y:0});
            for (const edge of expected) {
                const plus = svg.querySelector('[data-edge="'+edge+'"]');
                if (!plus) { failures.push([mask,edge]); continue; }
                const pt = new DOMPoint().matrixTransform(plus.getCTM());
                if (![...svg.querySelectorAll('g.edge path')].some(path=>
                    path.isPointInStroke(pt.matrixTransform(path.getCTM().inverse()))))
                    failures.push([mask,edge,'off wire']);
            }
        }
        window.architecture.restore({open:[],x:0,y:0});
        return failures;
    }''')
    assert missing == [], missing[:10]
    picker = frame.locator('select[aria-label="Insertion point"] option:checked')
    for button in frame.locator('[data-edge]').all():
        src, dst = button.get_attribute('data-edge').split(':')
        button.hover(timeout=3000)
        expect(button).to_have_css('opacity','1')
        button.click(timeout=3000)
        expect(picker).to_contain_text(f'after {src} → {dst}',timeout=15000)
        frame.get_by_role('button',name='Close', exact=True).click()


def test_sequential_collapsible_and_dark_conv_contrast(tmp_path):
    project_file = tmp_path / 'seq_meta.py'
    shutil.copy(ROOT / 'examples' / 'demo.py', project_file)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(project_file), '--port', str(port), '--no-browser'],
        cwd=ROOT, env=dict(os.environ, HOME=str(tmp_path)),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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

        from graphimo_core.client import Canvas, GraphimoClient
        client = GraphimoClient(url)
        canvas = Canvas('tester', port)
        created = canvas.apply('meta/create', dialect='byhand.pytorch', name='ConvSeqNet')
        view = canvas.model(created['id'])
        canvas.save_model(view, """import torch
from torch import nn

class ConvSeqNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(nn.Conv2d(1, 4, 3, padding=1), nn.GELU())
    def forward(self, x):
        return self.encoder(x)

def build_model():
    return ConvSeqNet()
""")
        client.run(created['instance'])
        client.wait(timeout=30)

        with sync_playwright() as pw:
            binary = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
            browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'] if binary else [])
            page = browser.new_page(viewport={'width': 1280, 'height': 860}, color_scheme='dark')
            page.goto(f"{url}/#{client.canvas_id}/{created['instance']}")
            page.wait_for_selector('iframe', timeout=10000)
            frame = page.frame_locator('iframe').first
            frame.locator('.expand-all').wait_for(state='visible', timeout=10000)
            collapsed = frame.locator('g.node.fam-conv.layer-card[data-kind="Sequential"]')
            expect(collapsed).to_have_count(1)
            expect(collapsed.locator('.layer-icon')).to_be_visible()
            frame.locator('.expand-all').click()
            frame.locator('.fam-conv .face').wait_for(state='visible', timeout=10000)
            expect(frame.locator('g.node.fam-conv.layer-card .layer-icon').first).to_be_visible()
            colors = page.locator('iframe').first.evaluate('''el => {
                const doc = el.contentDocument;
                const conv = doc.querySelector('.fam-conv .face');
                const lbl = doc.querySelector('.fam-conv .label');
                return {
                    groups: doc.querySelectorAll('.bh-diagram svg g.group').length,
                    faceFill: getComputedStyle(conv).fill,
                    lblFill: getComputedStyle(lbl).fill,
                };
            }''')
            assert colors['groups'] >= 1
            assert colors['faceFill'] == 'rgb(37, 61, 34)'
            assert colors['lblFill'] == 'rgb(245, 245, 247)'
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
