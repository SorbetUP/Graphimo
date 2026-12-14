from pathlib import Path

import pytest

from graphimo_web.project import Project
from graphimo_web.extensions import ExtensionManager
from graphimo_web.source import GraphError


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
        project.run(target)
        project.worker.join(60)
        assert project.state[target]['ports'][0]['text'] == '2'
    finally:
        project.close()


def test_live_flow_and_fallback():
    torch = pytest.importorskip('torch')
    from graphimo_web.addons.pytorch.architecture import architecture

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
    from graphimo_web.addons.pytorch.architecture import architecture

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
