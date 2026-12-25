from types import SimpleNamespace
from graphimo_core import addons
from graphimo_core.kernel import Kernel


def test_addon_dependency_order_and_failure(monkeypatch):
    def entry(name, **kwargs):
        return SimpleNamespace(name=name, load=lambda: SimpleNamespace(id=name, **kwargs))
    entries = [entry('child', requires_addons=['parent'],
                     extend=lambda parents: SimpleNamespace(id='child', value=parents['parent'].value)),
               entry('broken', requires_addons=['parent'], extend=lambda parents: 1/0),
               entry('cycle', requires_addons=['cycle']), entry('parent', value=12)]
    monkeypatch.setattr(addons.importlib.metadata, 'entry_points',
                        lambda group: entries if group == 'graphimo.addons' else [])
    plugins, errors = addons.discover()
    assert plugins['child'].value == 12 and {'broken','cycle'} <= errors.keys()
    monkeypatch.setenv('GRAPHIMO_DISABLED','parent, byhand.pytorch')
    plugins, errors = addons.discover()
    assert 'child' in errors and set(plugins) == {'dvc', 'presentation', 'monitor', 'colab', 'kaggle', 'deepnote', 'gdrive', 'onedrive', 'remote'}


def test_optional_monitor(monkeypatch, tmp_path):
    import os
    from graphimo_core.addons import monitor
    k = Kernel(tmp_path)
    k.manager = SimpleNamespace(provisioner=SimpleNamespace(pid=os.getpid()))
    assert k.resources()['threads'] >= 1
    monkeypatch.setattr(monitor, 'measure', lambda process: 1/0)
    assert k.resources()['rss'] > 0
    monkeypatch.setenv('GRAPHIMO_DISABLE_ADDONS','1')
    assert set(k.resources()) == {'rss','cpu_seconds'}


def test_missing_optional_runtime(monkeypatch):
    from graphimo_core import presets
    find = addons.importlib.util.find_spec
    monkeypatch.setattr(addons.importlib.util, "find_spec",
                        lambda name: None if name == "torch" else find(name))
    plugins, errors = addons.discover()
    assert "byhand.pytorch" not in plugins and "torch" in errors["byhand.pytorch"]
    assert "logit_lab" not in presets.available()


def test_preferences_survive_reopen_and_reject_stale_writes(tmp_path):
    from graphimo_core.canvases import Canvases
    from fastapi.testclient import TestClient
    shelf = Canvases(tmp_path, 1024**2)
    with TestClient(shelf.serve()) as client:
        client.headers['x-graphimo-token'] = client.get('/api/bootstrap').json()['token']
        data = dict(disabled=['monitor','presentation'], expected=[])
        assert client.post('/api/addon-settings', json=data).is_success
        assert client.post('/api/addon-settings', json=data).status_code == 400
    with TestClient(shelf.serve()) as client:
        client.headers['x-graphimo-token'] = client.get('/api/bootstrap').json()['token']
        assert 'monitor' in shelf.active.kernel.disabled_addons
        assert all(item['id'] != 'presentation' for item in client.get('/api/addons').json())


def test_gpu_missing_metrics_are_not_zero(monkeypatch):
    from graphimo_core.addons.monitor import accelerators
    monkeypatch.setattr('platform.system', lambda:'Windows')
    monkeypatch.setattr('shutil.which', lambda _: 'nvidia-smi')
    monkeypatch.setattr('subprocess.check_output', lambda *a, **k:'0, N/A, 120\n1, 23, N/A')
    metrics = accelerators()
    assert metrics['NVIDIA 0 VRAM (MiB)'] == 120
    assert 'NVIDIA 0 GPU (%)' not in metrics
    assert metrics['NVIDIA 1 GPU (%)'] == 23


def test_addon_version_constraints(monkeypatch):
    def entry(name, **kwargs):
        return SimpleNamespace(name=name, load=lambda: SimpleNamespace(id=name, **kwargs))
    entries = [entry('parent', version='1.2'),
               entry('ok', requires_addons=['parent'], requires_versions={'parent':'>=1'}),
               entry('old', requires_addons=['parent'], requires_versions={'parent':'<1'})]
    monkeypatch.setattr(addons.importlib.metadata, 'entry_points',
                        lambda group: entries if group == 'graphimo.addons' else [])
    plugins, errors = addons.discover()
    assert 'ok' in plugins and 'old' not in plugins and 'Incompatible' in errors['old']


def test_local_source_addon(tmp_path, monkeypatch):
    folder = tmp_path / 'example'
    folder.mkdir()
    (folder/'manifest.json').write_text('{"id":"local","entrypoint":"./addon.py"}')
    (folder/'addon.py').write_text('from .helper import number\nid="local"\nrequires_addons=["monitor"]')
    (folder/'helper.py').write_text('number=42')
    monkeypatch.setenv('GRAPHIMO_ADDON_PATH', str(folder))
    assert addons.discover()[0]['local'].number == 42
    assert 'local' in addons.discover(['monitor'])[1]
    assert 'local' not in addons.discover(['local'])[0]


def test_canvas_registry_shared_and_cleanup_once(tmp_path, monkeypatch):
    from graphimo_core.project import Project
    from graphimo_core.extensions import ExtensionManager
    from graphimo_core.new import TEMPLATE
    from graphimo_core import presets
    calls = []

    def cleanup(root):
        calls.append(('child', root))
        raise RuntimeError('failed cleanup')

    parent = SimpleNamespace(id='parent', close_canvas=lambda root: calls.append(('parent', root)))
    child = SimpleNamespace(id='child', requires_addons=['parent'], close_canvas=cleanup,
                            observe_call=lambda: None, observer_example={'interval': 2})

    def resolve(disabled):
        calls.append('discover')
        return {'parent': parent, 'child': child}, {}

    monkeypatch.setattr(addons, 'discover', resolve)
    path = tmp_path / 'main.py'
    path.write_text(TEMPLATE)
    project = Project(path)
    first = ExtensionManager(project)
    second = ExtensionManager(project)
    assert first.plugins is second.plugins is project.kernel.resource_plugins
    assert addons.observer_examples(first.plugins)['child']['interval'] == 2
    assert presets.catalog(plugins=first.plugins)
    project.reset()
    assert calls == ['discover']
    project.close()
    project.close()
    assert calls == ['discover', ('child', tmp_path), ('parent', tmp_path)]
    assert 'failed cleanup' in first.errors['child']
