"""A Group scope shows real ports, or no boundary card at all."""
import shutil
from pathlib import Path
import pytest
from graphimo_web.project import Project
from graphimo_web.scopes import ScopeManager
from graphimo_web.source import GraphError

DEMO = Path(__file__).parents[1] / 'examples' / 'demo.py'


@pytest.fixture
def project(tmp_path):
    path = tmp_path / 'demo.py'
    shutil.copy(DEMO, path)
    p = Project(path)
    yield p
    p.close()


def bounds(view):
    """The two synthetic Group interface cards, by id."""
    return {i['id']: i for i in view['instances'] if i['definition']['kind'] == 'boundary'}


def test_a_group_of_the_whole_graph_opens_and_shows_no_useless_boundary(project):
    """No crossing edge means nothing to expose: the scope is the blocks alone."""
    created = ScopeManager(project).create_from_selection('whole', list(project.model.instances))
    view = ScopeManager(project).view(created['scope'])
    assert [i['function'] for i in view['instances']] == ['generate', 'normalize', 'summarize', 'plot']
    assert bounds(view) == {}
    assert len(view['edges']) == 3
    assert view['group'] == {'inputs': [], 'return': 'None'}


def test_a_group_of_the_middle_of_the_graph_wires_its_input_to_the_first_block(project):
    """The reported defect: group_input stood alone, with no edge to anything."""
    created = ScopeManager(project).create_from_selection('middle', ['2a2b3c4d', '3a2b3c4d'])
    view = ScopeManager(project).view(created['scope'])
    cards = bounds(view)
    assert set(cards) == {'group_inputs', 'group_outputs'}
    assert [p['name'] for p in cards['group_inputs']['definition']['outputs']] == ['data']
    assert [p['name'] for p in cards['group_outputs']['definition']['inputs']] == ['data']
    wired = [e for e in view['edges'] if e['source'] == 'group_inputs']
    assert wired == [{'source': 'group_inputs', 'target': '2a2b3c4d', 'input': 'data', 'output': 0}]
    assert [e for e in view['edges'] if e['target'] == 'group_outputs'] == [
        {'source': '2a2b3c4d', 'target': 'group_outputs', 'input': 'data', 'output': 0}
    ]


def test_the_group_card_carries_the_ports_it_was_created_with(project):
    created = ScopeManager(project).create_from_selection('middle', ['2a2b3c4d', '3a2b3c4d'])
    card = next(i for i in project.view()['instances'] if i['id'] == created['instance'])
    assert [p['name'] for p in card['definition']['inputs']] == ['data']
    assert [p['name'] for p in card['definition']['outputs']] == ['data']
    assert card['bindings'] == {'data': 'g_generate_1a2b3c4d'}


def test_a_group_that_returns_nothing_refuses_an_output_connection_instead_of_crashing(project):
    created = ScopeManager(project).create_from_selection('whole', list(project.model.instances))
    scope = ScopeManager(project)
    with pytest.raises(GraphError, match='returns nothing'):
        scope.edit(created['scope'], 'connect', {
            'source': '1a2b3c4d', 'target': 'group_outputs', 'input': 'data', 'output': 0,
        })
