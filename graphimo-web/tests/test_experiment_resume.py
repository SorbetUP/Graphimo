"""Two independent kernels exchange JSON, without importing a checkpoint pickle."""
import time

import pytest

from graphimo_core.experiments import read
from graphimo_core.project import Project

NODE = '11111111'
SOURCE = '''# graphimo:node
def train(resume=None, pause=True):
    import time
    import torch
    from IPython.display import display
    torch.manual_seed(7)
    model = torch.nn.Linear(1, 1)
    if resume:
        model.load_state_dict({k:torch.tensor(v) for k,v in resume['weights'].items()})
    opt = torch.optim.SGD(model.parameters(), lr=0.1)
    x = torch.linspace(-1, 1, 32).view(-1, 1)
    for epoch in range(resume['epoch'] + 1 if resume else 1, 7):
        loss = (model(x) - (2*x+1)).square().mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        display({'application/json': {'epoch':epoch, 'loss':loss.item(),
                 'weights':{k:v.tolist() for k,v in model.state_dict().items()}}},
                 raw=True, metadata={'graphimo':{'step':epoch}}, display_id='training')
        if pause and epoch == 3:
            time.sleep(60)
    return model(torch.ones(1, 1)).item()

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 11111111
    g_train_11111111 = train()
    pass
    # graphimo:end
'''


def test_resume_and_reuse_in_another_canvas(tmp_path):
    pytest.importorskip('torch')
    path = tmp_path / 'train.py'
    path.write_text(SOURCE)
    project = Project(path)
    try:
        initial = project.run()
        for _ in range(500):
            if len(project.progress(NODE, initial)['items']) == 3 or not project.busy:
                break
            time.sleep(.1)
        assert project.busy and len(project.steps[NODE]) == 3
        last = project.steps[NODE][-1]['id']
        project.interrupt()
        project.worker.join(15)
        assert read(project, initial)['status'] == 'interrupted'
    finally:
        project.close()

    project = Project(path)
    try:
        step = project.snapshot_preview(NODE, last)['outputs'][0]['application/json']
        assert step['epoch'] == 3
        project.edit('binding', dict(id=NODE, input='pause', expression='False'))
        baseline = project.run()
        project.worker.join(40)
        record = read(project, baseline)['results'][NODE]
        assert record['status'] == 'valid'
        value = project.state[NODE]['ports'][0]['text']
        project.edit('source', {'source':project.model.source.replace('torch.nn.Linear(1, 1)',
                    'torch.nn.Sequential(torch.nn.Linear(1, 4), torch.nn.ReLU(), torch.nn.Linear(4, 1))')})
        changed = project.run()
        project.worker.join(30)
        revised = read(project, changed)['results'][NODE]
        assert revised['status'] == 'valid' and revised['digest'] != record['digest']
        project.restore(NODE, record['version'])
        assert project.state[NODE]['historical']
        assert project.state[NODE]['ports'][0]['text'] == value
    finally:
        project.close()

    other = tmp_path / 'other.py'
    other.write_text(SOURCE)
    second = Project(other)
    try:
        second.edit('binding', dict(id=NODE, input='resume', expression=repr(step)))
        resumed = second.run()
        second.worker.join(40)
        assert [row['step'] for row in second.progress(NODE, resumed)['items']] == [4, 5, 6]
        assert second.state[NODE]['ports'][0]['text'] == value
    finally:
        second.close()


def test_layer_diagnostics(tmp_path, monkeypatch):
    torch = pytest.importorskip('torch')
    from graphimo_core.addons.pytorch.diagnostics import observe
    model = torch.nn.Sequential(torch.nn.Linear(1,4), torch.nn.ReLU(), torch.nn.Linear(4,1))
    optimizer = torch.optim.SGD(model.parameters(), lr=.1)
    records = []
    def train():
        optimizer.zero_grad()
        model(torch.ones(8,1)).sum().backward()
        optimizer.step()
    monkeypatch.delenv('GRAPHIMO_DISABLE_ADDONS', raising=False)
    with observe(model, optimizer, every=2, emit=lambda i,x: records.append((i,x))):
        for _ in range(4):
            train()
    train()
    assert [i for i,x in records] == [2,4]
    row = records[0][1]['layers']['0']
    assert row['input'] == [8,1] and row['activation']['shape'] == [8,4]
    assert row['gradient']['shape'] == row['weight']['shape'] == [4,1]
    assert row['host_ms'] >= 0 and not model[0]._forward_hooks
    with observe(model, optimizer, every=1, emit=lambda *args: 1/0):
        train()
    monkeypatch.setenv('GRAPHIMO_DISABLE_ADDONS','1')
    with observe(model, optimizer, every=1, emit=lambda *args: records.append(args)):
        train()
    assert len(records) == 2


def test_record_layer_steps(tmp_path):
    import os
    pytest.importorskip('torch')
    if os.getenv('GRAPHIMO_DISABLE_ADDONS') == '1':
        pytest.skip('diagnostics addon disabled')
    path = tmp_path/'probe.py'
    path.write_text(SOURCE[:SOURCE.index('    for epoch')] + """    from graphimo_core.addons.pytorch.diagnostics import observe
    with observe(model, opt, every=1):
        for epoch in range(3):
            opt.zero_grad()
            model(x).square().mean().backward()
            opt.step()
    return 1
""" + SOURCE[SOURCE.index('if __name__'):])
    project = Project(path)
    try:
        run = project.run()
        project.worker.join(40)
        assert read(project, run)['status'] == 'completed', project.logs
        rows = project.progress(NODE, run)['items']
        assert len(rows) == 3
        assert rows[0]['metrics']['model.weight_rms'] != rows[-1]['metrics']['model.weight_rms']
        assert 'model.gradient_rms' in rows[0]['metrics']
        if project.kernel.resources():
            assert 'kernel.rss' in rows[0]['metrics']
    finally:
        project.close()


def test_external_training_observer(tmp_path, monkeypatch):
    import os
    import sys
    import sysconfig
    import subprocess
    pytest.importorskip('torch')
    path = tmp_path/'fit.py'
    path.write_text("""# graphimo:node
def build():
    import torch
    return torch.nn.Linear(2, 1)


# graphimo:node
def train(model):
    import torch
    opt = torch.optim.SGD(model.parameters(), lr=.1)
    for _ in range(3):
        opt.zero_grad()
        model(torch.ones(4,2)).sum().backward()
        opt.step()
    return 3

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 11111111
    g_build_11111111 = build()
    # graphimo:instance 22222222
    g_train_22222222 = train(model=g_build_11111111)
    pass
    # graphimo:end
""")
    subprocess.run([sys.executable,'-IS','-c',"""import sys,runpy,importlib.util
sys.path.append(sys.argv[1])
assert importlib.util.find_spec("graphimo_core") is None
assert runpy.run_path("fit.py",run_name="__main__")["g_train_22222222"] == 3""",
                    sysconfig.get_path('purelib')],cwd=tmp_path,check=True)
    for disabled in ('0','1'):
        monkeypatch.setenv('GRAPHIMO_DISABLE_ADDONS',disabled)
        p = Project(path)
        try:
            p.persist('observers.json', {'train':{'missing':{}, 'byhand.pytorch':{'every':1}}})
            run = p.run(force=True)
            p.worker.join(60)
            assert p.state['22222222']['ports'][0]['text'] == '3', p.logs
            steps = p.progress('22222222',run)['items']
            if disabled == '1':
                assert not steps
            else:
                assert [s['step'] for s in steps] == [1,2,3], p.logs
                assert steps[-1]['metrics']['model.activation_std'] == 0
                assert steps[-1]['metrics']['model.gradient_rms'] == 4
        finally:
            p.close()


def test_observer_failure_cannot_mask_user_error(monkeypatch):
    from graphimo_core import kernel_support
    from graphimo_core.kernel_support import observe_call
    from contextlib import contextmanager
    class Broken:
        @staticmethod
        @contextmanager
        def observe_call(args):
            try:
                yield
            finally:
                raise ValueError('cleanup')
    monkeypatch.setattr(kernel_support, 'runtime_addons', lambda: {'x': Broken})
    with pytest.raises(RuntimeError, match='original'):
        with observe_call({'x':{}}, {}):
            raise RuntimeError('original')


def test_native_training_attachment_after_interruption(tmp_path, monkeypatch):
    import io
    torch = pytest.importorskip('torch')
    from fastapi.testclient import TestClient
    from graphimo_core.server import create_app
    monkeypatch.delenv('GRAPHIMO_DISABLE_ADDONS', raising=False)
    path = tmp_path/'resume.py'
    path.write_text("""# graphimo:node
def build():
    import torch
    torch.manual_seed(133)
    return torch.nn.Linear(2, 1)


# graphimo:node
def train(model):
    import torch, time
    opt = torch.optim.Adam(model.parameters(), lr=.01)
    for _ in range(2):
        opt.zero_grad()
        model(torch.rand(5,2)).sum().backward()
        opt.step()
    time.sleep(60)
    return 2

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 11111111
    g_build_11111111 = build()
    # graphimo:instance 22222222
    g_train_22222222 = train(model=g_build_11111111)
    pass
    # graphimo:end
""")
    p = Project(path)
    try:
        p.persist('observers.json', {'train':{'byhand.pytorch':{'checkpoint_every':2}}})
        run = p.run()
        deadline = time.monotonic()+45
        while p.busy and not p.steps.get('22222222') and time.monotonic()<deadline:
            time.sleep(.1)
        p.interrupt()
        p.worker.join(15)
        assert read(p,run)['status']=='interrupted', p.logs
    finally:
        p.close()
    p = Project(path)
    try:
        row, = p.steps['22222222']
        assert not row['restorable']
        with TestClient(create_app(p)) as client:
            token = client.get('/api/bootstrap').json()['token']
            url = '/api/step-file/22222222/'+row['id']
            assert client.get(url).status_code == 401
            response = client.get(url, headers={'X-Graphimo-Token':token})
            assert response.status_code == 200
            checkpoint = torch.load(io.BytesIO(response.content), weights_only=True)
        assert checkpoint['step']==2
        def train(count, resume=None):
            torch.manual_seed(133)
            model = torch.nn.Linear(2,1)
            opt = torch.optim.Adam(model.parameters(),lr=.01)
            if resume:
                model.load_state_dict(resume['model'])
                opt.load_state_dict(resume['optimizer'])
                torch.set_rng_state(resume['rng'])
            for _ in range(count):
                opt.zero_grad()
                model(torch.rand(5,2)).sum().backward()
                opt.step()
            return model.state_dict()
        expected, actual = train(3), train(1,checkpoint)
        assert all(torch.equal(expected[key],actual[key]) for key in expected)
    finally:
        p.close()


def test_explicit_deep_layers_and_checkpoint_state(monkeypatch):
    torch = pytest.importorskip('torch')
    from graphimo_core.addons.pytorch import diagnostics
    from graphimo_core import kernel_support
    import io
    monkeypatch.delenv('GRAPHIMO_DISABLE_ADDONS', raising=False)
    model = torch.nn.Sequential(*(torch.nn.Linear(2, 2) for _ in range(20)))
    optimizer = torch.optim.Adam(model.parameters())
    scheduler = torch.optim.lr_scheduler.StepLR(optimizer, 1)
    stream = io.BytesIO()
    monkeypatch.setattr(kernel_support, 'publish_file', lambda step, name, write: write(stream))
    samples = []
    with diagnostics.observe(model, optimizer, layers=[str(i) for i in range(20)],
                             every=1, checkpoint_every=1, emit=lambda _, x: samples.append(x),
                             states={'scheduler':scheduler}):
        model(torch.ones(4,2)).sum().backward()
        optimizer.step()
    assert len(samples[0]['layers']) == 20
    assert samples[0]['layers']['19']['input_sample']['shape'] == [4,2]
    assert '19.activation_zero_fraction' in samples[0]
    stream.seek(0)
    saved = torch.load(stream, weights_only=True)
    assert saved['states']['scheduler'] == scheduler.state_dict()
    assert saved['phase'] == 'after_optimizer_step' and saved['training']
    import random
    replay = random.Random()
    replay.setstate(saved['python_rng'])
    assert replay.getstate() == random.getstate()
    if 'numpy_rng' in saved:
        import numpy as np
        samples = np.random.RandomState()
        samples.set_state(saved['numpy_rng'])
        assert samples.get_state()[1].tolist() == np.random.get_state()[1].tolist()
    assert not any(m._forward_hooks for m in model)
