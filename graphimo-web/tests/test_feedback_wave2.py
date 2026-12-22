import os
import socket
import subprocess
import sys
import time

from graphimo_core.client import Canvas, GraphimoClient
from graphimo_core.source import extract_module_dependencies


def test_extract_module_dependencies_transitive():
    src = """from __future__ import annotations
import math
import unused_mod

SCALE = 2.0
UNUSED = 999

def _inner(x):
    return math.sqrt(x)

def _outer(x):
    return _inner(x) * SCALE

# graphimo:node
def compute(val: float = 4.0) -> float:
    return _outer(val)

if __name__ == '__main__':
    pass
"""
    snippet = "def compute(val: float = 4.0) -> float:\n    return _outer(val)\n"
    deps = extract_module_dependencies(src, [snippet])
    assert 'import math' in deps
    assert 'SCALE = 2.0' in deps
    assert 'def _inner' in deps
    assert 'def _outer' in deps
    assert 'unused_mod' not in deps
    assert 'UNUSED' not in deps
    assert 'def compute' not in deps
    assert '__future__' not in deps


def test_library_save_and_group_preserve_deps(tmp_path):
    project_file = tmp_path / 'deps_demo.py'
    project_file.write_text("""import math

FACTOR = 3.0

def _scale(x):
    return math.ceil(x * FACTOR)

# graphimo:node
def step_a(x: float = 1.5) -> float:
    return _scale(x)

# graphimo:node
def step_b(v: float = 1.0) -> float:
    return v + 1.0

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 11111111
    a = step_a()
    # graphimo:instance 22222222
    b = step_b(v=a)
    pass
    # graphimo:end
""")
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(project_file), '--port', str(port), '--no-browser'],
        env=dict(os.environ, HOME=str(tmp_path)),
    )
    try:
        for _ in range(100):
            try:
                client = GraphimoClient(url)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError('server')

        # 1. library/save carries over import math, FACTOR, _scale
        client._request('library/save', {'name': 'step_a', 'scope': 'Personal'})
        saved = (tmp_path / '.graphimo/personal/step_a.py')
        if not saved.exists():
            # Personal library defaults under HOME
            saved = next(tmp_path.rglob('step_a.py'))
        text = saved.read_text()
        assert 'import math' in text
        assert 'FACTOR = 3.0' in text
        assert 'def _scale' in text

        # 2. group/from-selection carries over helpers and executes cleanly
        canvas = Canvas('tester', port)
        canvas.apply('group/from-selection', name='combo', ids=['11111111', '22222222'])
        group_file = next((tmp_path / 'groups').glob('combo_*.py'))
        gtext = group_file.read_text()
        assert 'import math' in gtext
        assert 'def _scale' in gtext
        group_id = client.state()['instances'][0]['id']
        client.run(group_id)
        client.wait(timeout=30)
        assert client.outputs(group_id)['status'] == 'valid'
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_log_metric_and_sweep(tmp_path):
    project_file = tmp_path / 'sweep_demo.py'
    project_file.write_text("""# graphimo:node
def train(seed: int = 0):
    from graphimo_core import log_metric
    score = float(seed + 10)
    log_metric(step=0, loss=1.0 / (seed + 1), score=score)
    return {'score': score}

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 11111111
    out = train()
    pass
    # graphimo:end
""")
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(project_file), '--port', str(port), '--no-browser'],
        env=dict(os.environ, HOME=str(tmp_path)),
    )
    try:
        for _ in range(100):
            try:
                client = GraphimoClient(url)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError('server')

        res = client.run('11111111')
        client.wait(timeout=30)
        records = list(client.metrics('11111111', res['run_id']))
        assert len(records) == 1
        assert records[0]['metrics']['score'] == 10.0

        agg = client.sweep('11111111', param='seed', values=(1, 3))
        assert agg['summary']['score']['n'] == 2
        assert agg['summary']['score']['mean'] == 12.0
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_library_save_and_link_metablock(tmp_path):
    from graphimo_core.canvases import Canvases
    canvases = Canvases(tmp_path, 1024**2)
    canvases.change('create', 'ML/source')
    canvases.change('create', 'ML/consumer')
    canvases.change('open', 'ML/source')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen(
        [sys.executable, '-m', 'graphimo_core', str(tmp_path), '--port', str(port), '--no-browser'],
        env=dict(os.environ, HOME=str(tmp_path)),
    )
    try:
        for _ in range(100):
            try:
                client = GraphimoClient(url)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError('server')

        client.open_canvas('ML/source')
        created = client.meta_create('byhand.pytorch', 'SharedNet')
        inst_id = created['instance']
        fn_name = next(n['function'] for n in client.state()['instances'] if n['id'] == inst_id)

        # Save the complete MetaBlock to ancestor project library (ML/.components)
        libs = client._request('library/save', {'name': fn_name, 'scope': 'Project · ML'})
        assert fn_name in libs['Project · ML']

        # Open consumer canvas and add the MetaBlock linked (shared_<fn>.py)
        client.open_canvas('ML/consumer')
        added = client._request('library/add', {'name': fn_name, 'scope': 'Project · ML', 'linked': True})
        assert added['id']
        assert (tmp_path / 'ML/consumer' / f'shared_{fn_name}.py').is_symlink()
        assert any(n['function'] == fn_name for n in client.state()['instances'])
    finally:
        proc.terminate()
        proc.wait(timeout=10)
