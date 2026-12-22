import socket
import subprocess
import sys
import time
import os

from graphimo_core.canvases import Canvases
from graphimo_core.client import Canvas, GraphimoClient
from graphimo_core.new import TEMPLATE


def _start_collection_server(root):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(root), '--port', str(port), '--no-browser'],
        env=dict(os.environ, HOME=str(root)),
    )
    for _ in range(100):
        try:
            GraphimoClient(url)
            return proc, port, url
        except OSError:
            time.sleep(0.1)
    proc.terminate()
    raise TimeoutError('server')


def test_collection_token_layout_upsert_and_helpers(tmp_path):
    Canvases(tmp_path, 1024**2).change('create', 'Base/init')
    proc, port, url = _start_collection_server(tmp_path)
    try:
        client = GraphimoClient(url)
        # 1. Switching / creating canvases does not invalidate token (no HTTP 401)
        client.create_canvas('ProjA/first')
        assert client.state()['instances'] == []
        client.open_canvas('Base/init')
        assert 'ProjA/first' in client.canvases()['names']

        # 2. Canvas.create_canvas + edit/upsert_node + auto_layout + layout keep revision synced
        canvas = Canvas('ml-agent', port)
        canvas.create_canvas('ProjB/exp')

        res1 = canvas.apply(
            'edit/upsert_node',
            source='def step_one(x: float = 2.0) -> float:\n    return x * 3\n',
            x=80,
            y=80,
        )
        assert res1['created'] is True
        id1 = res1['id']

        res2 = canvas.apply(
            'edit/upsert_node',
            source='def step_two(v: float = 1.0) -> float:\n    return v + 5\n',
            x=80,
            y=80,
        )
        assert res2['created'] is True
        id2 = res2['id']

        # Update existing function without clobbering rest of file
        res1_upd = canvas.apply(
            'edit/upsert_node',
            source='def step_one(x: float = 4.0) -> float:\n    return x * 3\n',
        )
        assert res1_upd['created'] is False

        # Connect id1 -> id2 and run auto_layout via Canvas (must keep revision in sync)
        canvas.apply('edit/connect', source=id1, target=id2, input='v', output=0)
        laid_out = canvas.auto_layout()
        pos = laid_out['positions']
        assert pos[id1]['x'] < pos[id2]['x']

        # Single-node layout via Canvas.layout must also keep revision in sync
        canvas.layout(id=id1, x=60, y=140)
        canvas.layout({id2: {'x': 420, 'y': 140}})

        # Running immediately after layout must NOT raise HTTP 409
        canvas.apply('run', id=id2)
        canvas.wait()

        rt2 = canvas.outputs(id2)
        assert rt2['status'] == 'valid'
        assert canvas.errors() == {}

        # Verify edit/source with auto_layout=True
        updated_src = TEMPLATE.replace(
            '    pass',
            '    # graphimo:instance aaaaaaaa\n'
            '    a = example()\n'
            '    # graphimo:instance bbbbbbbb\n'
            '    b = example(value=a)\n'
            '    pass',
        )
        canvas.apply('edit/source', source=updated_src, auto_layout=True)
        snap = canvas.read()
        nodes = {n['id']: n['position'] for n in snap['graph']['instances']}
        assert nodes['aaaaaaaa']['x'] < nodes['bbbbbbbb']['x']
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_agent_visual_role_is_explicit_and_survives_rename(tmp_path):
    import pytest
    from urllib.error import HTTPError
    from playwright.sync_api import expect, sync_playwright

    Canvases(tmp_path, 1024**2).change('create', 'Example')
    proc, port, url = _start_collection_server(tmp_path)
    try:
        canvas = Canvas('designer', port)
        assert 'chart' in canvas.read()['block_roles']
        with pytest.raises(HTTPError):
            canvas.apply('edit/upsert_node', source='def bad(): return 1', role='invalid')
        assert 'def bad' not in canvas.read()['graph']['source']
        first = canvas.apply('edit/upsert_node', source='def load_x(): return 1', role='chart')['id']
        second = canvas.apply('edit/add', function='load_x', x=420)['id']
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.goto(url)
            a, b = [page.locator('#node-' + i) for i in (first, second)]
            expect(a).to_have_attribute('data-role', 'chart')
            expect(b).to_have_attribute('data-role', 'function')
            canvas.apply('edit/function', name='load_x', source='# graphimo:node\ndef plot_x(): return 1')
            canvas.layout(id=first, x=100, y=100, width=320)
            canvas.auto_layout()
            page.reload()
            expect(a.locator('.node-heading strong')).to_have_text('plot_x')
            expect(a).to_have_attribute('data-role', 'chart')
            expect(b).to_have_attribute('data-role', 'function')
            source = canvas.read()['graph']['source']
            canvas.layout(id=second, x=420, y=100, role='table')
            expect(b).to_have_attribute('data-role', 'table')
            assert canvas.read()['graph']['source'] == source
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_compact_agent_reuse_and_conflicts(tmp_path):
    import json
    from urllib.error import HTTPError

    import pytest
    from playwright.sync_api import expect, sync_playwright

    Canvases(tmp_path, 1024**2).change('create', 'Demo/Run')
    library = tmp_path / 'Demo' / '.components'
    library.mkdir(exist_ok=True)
    (library / 'double.py').write_text('def double(x=7): return x*2\n')
    proc, port, url = _start_collection_server(tmp_path)
    try:
        canvas = Canvas('agent', port)
        stale = Canvas('other', port)
        scope = 'Project · Demo'
        assert canvas.brief('DOU')['library'][scope] == ['double']
        first = canvas.reuse('double', scope=scope, linked=True, role='source')
        second = canvas.reuse('double', x=430)
        with pytest.raises(HTTPError) as conflict:
            stale.reuse('example')
        assert conflict.value.code == 409
        final = canvas.create('def report(amount): return amount + 1', role='table', x=770)
        with pytest.raises(HTTPError, match='already exists'):
            canvas.create('def report(): return 0')
        assert canvas.brief(final)['blocks'][final]['status'] == 'blocked'
        canvas.connect(first, final, 'amount')
        with pytest.raises(HTTPError, match='already bound'):
            canvas.connect(second, final, 'amount')
        assert canvas.publish('report', scope) == {'name': 'report', 'scope': scope}
        assert canvas.brief('report')['library'][scope] == ['report']
        brief = canvas.brief()
        assert brief['blocks'][final]['bindings'] == {'amount': [first, 0]}
        assert brief['functions']['report']['required'] == ['amount']
        assert 'source' not in brief['functions']['report']
        assert 'amount + 1' in canvas.brief(final, source=True)['functions']['report']['source']
        canvas.apply('run', id=final)
        done = canvas.wait(timeout=45, compact=True)
        assert done['blocks'][final]['status'] == 'valid'
        assert len(json.dumps(done)) < len(json.dumps(canvas.read()['graph']))
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.goto(url)
            for ident, role in [(first, 'source'), (second, 'function'), (final, 'table')]:
                expect(page.locator('#node-' + ident)).to_have_attribute('data-role', role)
            expect(page.locator('#node-' + final)).to_have_attribute('data-status', 'valid')
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_graphimo_skill_examples(tmp_path):
    """Run the published snippets together on a disposable collection."""
    import re
    from pathlib import Path

    skill = Path(__file__).resolve().parents[2] / '.agents/skills/graphimo/SKILL.md'
    examples = re.findall(r'^```python\n(.*?)^```$', skill.read_text(encoding='utf-8'), re.M | re.S)
    assert len(examples) >= 2
    Canvases(tmp_path, 1024**2).change('create', 'Example')
    proc, port, url = _start_collection_server(tmp_path)
    try:
        subprocess.run(
            [sys.executable, '-c', '\n'.join(examples)], check=True, timeout=150,
            env=dict(os.environ, HOME=str(tmp_path), GRAPHIMO_PORT=str(port)),
        )
        blocks = Canvas('reviewer', port).brief()['blocks']
        by_name = {row['function']: ident for ident, row in blocks.items()}
        result = blocks[by_name['scale']]
        assert result['status'] == 'valid'
        assert result['bindings'] == {'value': [by_name['sample'], 0]}
        assert blocks[by_name['sample']]['role'] == 'source'
    finally:
        proc.terminate()
        proc.wait(timeout=10)
