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
