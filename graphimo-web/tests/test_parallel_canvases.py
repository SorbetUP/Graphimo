import os
import socket
import subprocess
import sys
import time

from graphimo_core.canvases import Canvases
from graphimo_core.client import Canvas, GraphimoClient
from graphimo_core.new import TEMPLATE


def _start_server(root):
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


def test_parallel_canvas_execution_and_switching(tmp_path):
    gate = tmp_path / 'release.gate'
    a_dir = Canvases(tmp_path, 1024**2).change('create', 'Work/alpha')
    (a_dir / 'main.py').write_text(
        TEMPLATE.replace(
            'def example(value: float = 1.0) -> float:\n    return value * 2',
            'def wait_gate(path: str) -> str:\n'
            '    import pathlib, time\n'
            '    p = pathlib.Path(path)\n'
            '    while not p.exists():\n'
            '        time.sleep(0.05)\n'
            '    return "alpha-done"\n',
        ).replace(
            '    pass',
            f'    # graphimo:instance a1111111\n'
            f'    res = wait_gate(path={str(gate)!r})\n'
            f'    pass',
        )
    )
    proc, port, url = _start_server(tmp_path)
    try:
        client_a = GraphimoClient(url)
        client_a.open_canvas('Work/alpha')
        client_a.run('a1111111')

        # Wait until alpha is actively running
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if client_a.state()['busy']:
                break
            time.sleep(0.05)
        assert client_a.state()['busy'] is True

        # While alpha is running, create and run beta in parallel with a second client
        client_b = GraphimoClient(url)
        client_b.create_canvas('Work/beta')
        listing = client_b.canvases()
        assert 'Work/alpha' in listing['running']

        canvas_b = Canvas('browser-user', port)
        res_b = canvas_b.apply(
            'edit/upsert_node',
            source='def fast_task(x: int = 7) -> int:\n    return x * 6\n',
        )
        bid = res_b['id']
        canvas_b.apply('run', id=bid)
        canvas_b.wait(timeout=30)
        assert canvas_b.outputs(bid)['status'] == 'valid'

        # Alpha must still be alive and running independently
        assert client_a.state()['busy'] is True

        # Release alpha and verify it completes cleanly
        gate.write_text('go')
        client_a.wait(timeout=30)
        assert client_a.outputs('a1111111')['status'] == 'valid'
    finally:
        gate.write_text('go')
        proc.terminate()
        proc.wait(timeout=10)
