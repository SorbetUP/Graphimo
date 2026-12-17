from pathlib import Path

import pytest

from graphimo_core.project import Project
from graphimo_core.extensions import ExtensionManager
from graphimo_core.source import GraphError


def test_model_as_input(tmp_path):
    pytest.importorskip('torch')
    path = tmp_path / 'demo.py'
    demo = (Path(__file__).parents[1] / 'examples/demo.py').read_text()
    path.write_text("""# graphimo:node
def infer(model):
    import torch
    return model(torch.ones(1, 3)).shape[-1]

""" + demo)
    project = Project(path)
    try:
        manager = ExtensionManager(project)
        created = manager.create('byhand.pytorch', 'Qwen4', {})
        ident = created['id']
        view = manager.view(ident)
        with pytest.raises(GraphError, match='Line 1'):
            manager.edit(ident, 'save_model', dict(view, source='def build_model(:'))
        assert manager.view(ident)['revision'] == view['revision']
        project.run(created['instance'])
        project.worker.join(60)
        port = project.state[created['instance']]['ports'][0]
        assert port['devices'] == ['meta'] and port['parameters'] > 0
        source = 'import torch\ndef build_model():\n    return torch.nn.Linear(3, 2)\n'
        manager.edit(ident, 'save_model', dict(view, source=source))
        target = project.edit('add', {'function': 'infer'})['id']
        project.edit('connect', {'source': created['instance'], 'target': target, 'input': 'model', 'output': 0})
        project.run(created['instance'])
        project.worker.join(60)
        assert project.state[target]['ports'][0]['text'] == '2'
    finally:
        project.close()


def test_live_flow_and_fallback():
    torch = pytest.importorskip('torch')
    from graphimo_core.addons.pytorch.architecture import architecture

    class Residual(torch.nn.Module):
        def forward(self, x):
            return torch.sigmoid(x) + torch.relu(x)

    graph = architecture(Residual())
    assert graph['mode'] == 'flow'
    assert graph['nodes'][3]['inputs'] == [1, 2]
    assert graph['curves'][graph['nodes'][1]['curve']][32] == .5

    class Conditional(torch.nn.Module):
        def forward(self, x):
            return x if x.sum() > 0 else -x

    assert architecture(Conditional())['mode'] == 'modules'


def test_custom_mixer_forward_and_residual():
    torch = pytest.importorskip('torch')
    from graphimo_core.addons.pytorch.architecture import architecture

    class Mixer(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.down = torch.nn.Linear(32, 8)
            self.up = torch.nn.Linear(8, 32)

        def forward(self, x):
            gate = self.up(torch.nn.functional.gelu(self.down(x))).sigmoid()
            return (gate * x).mean(-1)

    model = torch.nn.Sequential(Mixer(), torch.nn.ReLU())
    graph = architecture(model)
    ops = [n for n in graph['nodes'] if n.get('parent') == 1]
    assert [n['kind'] for n in ops] == ['Input', 'Linear', 'GELU', 'Linear', 'Sigmoid', 'mul', 'mean']
    assert ops[1]['widths'] == [32, 8]
    assert graph['curves'][ops[4]['curve']][32] == .5
    assert graph['nodes'][ops[-1]['inputs'][0]] == ops[-2]
    assert [graph['nodes'][i]['kind'] for i in ops[-2]['inputs']] == ['Sigmoid', 'Input']


def test_cpu_layer_library_and_saved_class(tmp_path):
    torch = pytest.importorskip("torch")
    from graphimo_core.addons.pytorch import CPU_MODEL, REFERENCE, addon
    from graphimo_core.addons.pytorch.layers import catalog
    from graphimo_core.addons.pytorch.architecture import architecture
    source = """import torch
from torch import nn

class Scale(nn.Module):
    def forward(self, x):
        return x * 2

def build_model():
    return Scale()
"""
    library = {}
    addon.learn(source, library)
    assert 'Scale' in library
    assert {c['name'] for c in catalog()} >= {'Linear', 'ReLU', 'Sigmoid', 'GELU'}
    modified = addon.prepare(dict(source=CPU_MODEL, target=0, layer=0, args=''), library)['source']
    space = {}
    exec(modified, space)
    model = space['build_model']()
    assert model(torch.ones(1, 3)).shape == (1, 2)
    assert type(model[-1]).__name__ == 'Scale'
    entries = addon.prepare(dict(source=REFERENCE), {})
    before_head = next(i for i,t in enumerate(entries['targets']) if t.endswith('before LM Head'))
    linear = next(i for i,l in enumerate(entries['layers']) if l['name'] == 'Linear')
    modified = addon.prepare(dict(source=REFERENCE, target=before_head, layer=linear, args='2048, 2048'), {})['source']
    exec(modified, space)
    nodes = architecture(space['build_model']())['nodes']
    head = next(n for n in nodes if n['kind'] == 'LM Head')
    assert nodes[head['inputs'][0]]['widths'] == [2048, 2048]


def test_linear_dimensions_and_before_forward_call():
    pytest.importorskip('torch')
    from graphimo_core.addons.pytorch import CPU_MODEL, addon
    places = addon.prepare(dict(source=CPU_MODEL), {})["positions"]
    assert [p['width'] for p in places if 'gap' in p] == [3, 8, 8, 2]
    source = """import torch
from torch import nn
class Net(nn.Module):
    def __init__(self):
        super().__init__()
        self.head = nn.Linear(8, 2)
    def forward(self, x):
        return self.head(x)
def build_model():
    return Net()
"""
    choices = addon.prepare(dict(source=source), {})
    relu = next(i for i,l in enumerate(choices['layers']) if l['name'] == 'ReLU')
    point = next(i for i,p in enumerate(choices['positions']) if p.get('side') == 'before')
    result = addon.prepare(dict(source=source, layer=relu, target=point, args=''), {})
    assert 'self.head(self.relu(x))' in result['source']


def test_split_skip_and_external_input():
    torch = pytest.importorskip('torch')
    from graphimo_core.addons.pytorch.architecture import architecture

    class Branch(torch.nn.Module):
        def forward(self, x, external):
            left, right = x.chunk(2, dim=-1)
            return torch.cat([left.relu() + left, right + external], dim=-1)

    model = Branch()
    assert model(torch.ones(1, 4), torch.ones(1, 2)).shape == (1, 4)
    nodes = architecture(model)['nodes']
    branches = [i for i, n in enumerate(nodes) if n['kind'] == 'getitem']
    assert len(branches) == 2
    merges = [n['inputs'] for n in nodes if n['kind'] == '+']
    assert branches[0] in merges[0]
    assert set(merges[1]) == {branches[1], 1}
    assert len(next(n for n in nodes if n['kind'] == 'cat')['inputs']) == 2


def test_reference_connection_matrix():
    """Each arrow in the bundled overview maps to a distinct Python operand."""
    import json
    from graphimo_core.addons.pytorch import REFERENCE, addon
    torch = pytest.importorskip('torch')
    graph = json.loads((addon.web_dir / 'data/preview.json').read_text())['architecture']
    nodes = graph['nodes']
    edges = {nodes[i]['name'] + ':' + dst['name'] for dst in nodes[:12] for i in dst['inputs']}
    options = addon.prepare({'source':REFERENCE}, {})
    targets = {p['edge']:i for i,p in enumerate(options['positions']) if 'edge' in p}
    assert set(targets) == edges
    layer = next(i for i,l in enumerate(options['layers']) if l['name']=='Identity')
    for edge, target in targets.items():
        updated = addon.prepare(dict(source=REFERENCE, layer=layer, target=target, args=''), {})['source']
        namespace = {}
        exec(compile(updated, edge, 'exec'), namespace)
        model = namespace['build_model']()
        from graphimo_core.addons.pytorch.architecture import architecture
        root = [n for n in architecture(model)['nodes'] if 'parent' not in n]
        links = {(root[i]['name'], dst['name']) for dst in root for i in dst['inputs']}
        src, dst = edge.split(':')
        assert (src, 'identity') in links and ('identity', dst) in links, edge
        assert (src, dst) not in links


def test_restore_sequential_architecture(tmp_path):
    from graphimo_core.experiments import checkout
    pytest.importorskip('torch')
    path = tmp_path/'demo.py'
    path.write_text((Path(__file__).parents[1]/'examples/demo.py').read_text())
    project = Project(path)
    try:
        manager = ExtensionManager(project)
        created = manager.create('byhand.pytorch', 'Net', {'template':'sequential'})
        key, node = created['id'], created['instance']
        old = manager.view(key)
        manager.layout(key, 'forward', '0', 123, 456)
        run = project.run(node)
        project.worker.join(45)
        assert project.state[node]['status'] == 'valid'
        manager.edit(key, 'save_model', dict(old, source=old['source'].replace('GELU', 'ReLU')))
        manager.layout(key, 'forward', '0', 200, 300)
        checkout(project, run, project.revision)
        assert manager.view(key)['source'] == old['source']
        assert manager.view(key)['layout']['0']['x'] == 123
        project.edit('undo', {})
        assert 'ReLU' in manager.view(key)['source']
        assert manager.view(key)['layout']['0']['x'] == 200
        project.edit('redo', {})
        project.run(node)
        project.worker.join(45)
        assert 'GELU' in str(project.state[node]['ports'][0]['architecture'])
    finally:
        project.close()


def test_layer_picker_rejects_changed_component(monkeypatch):
    from graphimo_core.addons.pytorch import CPU_MODEL, layers
    monkeypatch.setattr(layers, 'catalog', lambda: [])
    saved = {'a': dict(name='ReLU', args='', category='Saved')}
    choice = layers.prepare(CPU_MODEL, {}, saved)['layers'][0]
    saved['a']['name'] = 'Sigmoid'
    with pytest.raises(ValueError, match='changed'):
        layers.prepare(CPU_MODEL, dict(layer=0, target=0, args='', component=choice.get('component')), saved)
