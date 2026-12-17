from types import SimpleNamespace
from graphimo_web import addons
from graphimo_web.kernel import Kernel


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
    assert 'child' in errors and not plugins


def test_optional_monitor(monkeypatch, tmp_path):
    import os
    from graphimo_web.addons import monitor
    k = Kernel(tmp_path)
    k.manager = SimpleNamespace(provisioner=SimpleNamespace(pid=os.getpid()))
    assert k.resources()['threads'] >= 1
    monkeypatch.setattr(monitor, 'measure', lambda process: 1/0)
    assert k.resources()['rss'] > 0
    monkeypatch.setenv('GRAPHIMO_DISABLE_ADDONS','1')
    assert set(k.resources()) == {'rss','cpu_seconds'}


def test_missing_optional_runtime(monkeypatch):
    from graphimo_web import presets
    find = addons.importlib.util.find_spec
    monkeypatch.setattr(addons.importlib.util, "find_spec",
                        lambda name: None if name == "torch" else find(name))
    plugins, errors = addons.discover()
    assert "byhand.pytorch" not in plugins and "torch" in errors["byhand.pytorch"]
    assert "logit_lab" not in presets.available()
