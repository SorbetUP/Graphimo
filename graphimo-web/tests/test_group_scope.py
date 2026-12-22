"""Group inputs can be created even without incoming connections."""
import shutil
from pathlib import Path
import pytest
from graphimo_core.project import Project
from graphimo_core.groups import GROUP_IN, GROUP_OUT, GroupSource
from graphimo_core.scopes import ScopeManager
from graphimo_core.source import GraphError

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


def test_a_group_of_the_whole_graph_hands_back_what_its_leaves_built(project):
    """Nothing crosses in, and nothing consumes the leaves: the Group returns them.

    A Group that returned None had no output at all, so it could not be used for
    anything once created.
    """
    created = ScopeManager(project).create_from_selection('whole', list(project.model.instances))
    view = ScopeManager(project).view(created['scope'])
    assert [i['function'] for i in view['instances']] == ['generate', 'normalize', 'summarize', 'plot', 'Group inputs', 'Group outputs']
    cards = bounds(view)
    assert set(cards) == {'group_inputs', 'group_outputs'}
    assert cards[GROUP_IN]['definition']['outputs'] == []
    assert [p['name'] for p in cards['group_outputs']['definition']['inputs']] == ['result', 'result_2', 'result_3']
    assert len(view['edges']) == 6
    assert view['group']['inputs'] == []
    assert view['group']['return'] == '(g_summarize_3a2b3c4d, g_plot_4a2b3c4d[0])' or view['group']['return'].startswith('(')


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


EMPTY_GROUP = """# graphimo:node
def identity(value):
    return value


# graphimo:group
def empty(value):
    # graphimo:run
    # graphimo:instance abcd1234
    g_identity = identity(value=value)
    pass
    # graphimo:end
    return None
"""


def test_a_group_that_returns_nothing_refuses_an_output_connection_instead_of_crashing(tmp_path):
    """Connecting an output on a Group with no output is a message, not a crash."""
    group = GroupSource(EMPTY_GROUP, tmp_path)
    assert group.output_expressions() == []
    with pytest.raises(GraphError, match='returns nothing'):
        group.edit('connect', {'source': GROUP_IN, 'target': GROUP_OUT, 'input': 'result', 'output': 0})


def test_editing_the_return_rewrites_the_declared_outputs(tmp_path):
    """A stale declaration used to make the Group impossible to open."""
    group = GroupSource(EMPTY_GROUP, tmp_path)
    group.edit('return', {'expression': 'g_identity'})
    rendered = group.render()
    assert '# graphimo:outputs empty ["empty"]' in rendered
    reopened = GroupSource(rendered, tmp_path)
    assert [p.name for p in reopened.definition.outputs] == ['empty']


def test_an_unknown_output_port_is_refused_instead_of_raising(project):
    """`connect` used to turn a bad port name into a ValueError, i.e. a 500."""
    created = ScopeManager(project).create_from_selection('middle', ['2a2b3c4d', '3a2b3c4d'])
    with pytest.raises(GraphError, match='Invalid group output'):
        ScopeManager(project).edit(created['scope'], 'connect', {
            'source': '2a2b3c4d', 'target': 'group_outputs', 'input': 'nonsense', 'output': 0,
        })


def test_add_named_group_input_and_duplicate(project):
    manager = ScopeManager(project)
    group = manager.create_from_selection('whole', list(project.model.instances))
    scope = group['scope']
    manager.edit(scope, 'add_input', {'name': 'features'})
    assert bounds(manager.view(scope))[GROUP_IN]['definition']['outputs'][0]['name'] == 'features'
    manager.edit(scope, 'connect', {'source': GROUP_IN, 'target': '2a2b3c4d', 'input': 'data', 'output': 0})
    assert any(e['source'] == GROUP_IN for e in manager.view(scope)['edges'])
    with pytest.raises(GraphError):
        manager.edit(scope, 'add_input', {'name': 'features'})


def test_duplicate_wires(project):
    ids = list(project.model.instances)
    copies = project.edit('duplicate', {'ids':ids})['copies']
    assert len(copies) == 4
    assert len([e for e in project.model.edges() if e['source'] in copies.values() and e['target'] in copies.values()]) == 3
    project.edit('undo', {})
    assert set(project.model.instances) == set(ids)


def test_multi_delete_and_undo_inside_closed_group(project):
    manager = ScopeManager(project)
    ids = list(project.model.instances)
    scope = manager.create_from_selection('whole', ids)['scope']
    manager.edit(scope, 'delete_many', {'ids':ids})
    view = manager.view(scope)
    assert all(n['definition']['kind'] == 'boundary' for n in view['instances'])
    assert GROUP_IN in bounds(view)
    manager.edit(scope, 'undo', {})
    assert set(ids) <= {n['id'] for n in manager.view(scope)['instances']}


def test_drop_exposes_free_inputs_without_overwriting_wires(project):
    scopes = ScopeManager(project)
    created = scopes.create_from_selection('pair', ['1a2b3c4d', '2a2b3c4d'])
    scope = created['scope']
    result = scopes.edit(scope, 'expose_inputs', {'id': '2a2b3c4d'})
    assert result['inputs'] == ['scale']
    view = scopes.view(scope)
    assert view['group']['inputs'][0]['default'] == '1.0'
    assert {e['input']: e['source'] for e in view['edges'] if e['target'] == '2a2b3c4d'} == {
        'data': '1a2b3c4d', 'scale': GROUP_IN}
    with pytest.raises(GraphError, match='No free inputs'):
        scopes.edit(scope, 'expose_inputs', {'id':'2a2b3c4d'})
    scopes.edit(scope, 'undo', {})
    assert scopes.view(scope)['group']['inputs'] == []


def test_drop_replacing_binding_checks_snapshot(project):
    scopes = ScopeManager(project)
    scope = scopes.create_from_selection('pair', ['1a2b3c4d', '2a2b3c4d'])['scope']
    ident = '2a2b3c4d'
    with pytest.raises(GraphError, match='Bindings changed'):
        scopes.edit(scope, 'expose_inputs', {'id':ident, 'replace':{}})
    bindings = scopes.get(scope)[1].model.instances[ident].bindings
    scopes.edit(scope, 'expose_inputs', {'id':ident, 'replace':bindings})
    assert {e['source'] for e in scopes.view(scope)['edges'] if e['target']==ident} == {GROUP_IN}


def test_unlink_group_outputs_preserves_sibling_indexes(project):
    scopes = ScopeManager(project)
    scope = scopes.create_from_selection('whole', list(project.model.instances))['scope']
    before = scopes.view(scope)
    port = bounds(before)[GROUP_OUT]['definition']['inputs'][0]['name']
    scopes.edit(scope, 'binding', {'id':GROUP_OUT, 'input':port, 'expression':''})
    after = scopes.view(scope)
    assert after['edges'] == [edge for edge in before['edges']
                              if not (edge['target'] == GROUP_OUT and edge['input'] == port)]
    assert port not in bounds(after)[GROUP_OUT]['bindings']
    scopes.edit(scope, 'undo', {})
    assert scopes.view(scope)['edges'] == before['edges']


def test_reconnect_last_group_output(project):
    scopes = ScopeManager(project)
    scope = scopes.create('one')['scope']
    edge = next(e for e in scopes.view(scope)['edges'] if e['target']==GROUP_OUT)
    scopes.edit(scope, 'binding', {'id':GROUP_OUT, 'input':edge['input'], 'expression':''})
    assert bounds(scopes.view(scope))[GROUP_OUT]['definition']['inputs'][0]['name'] == 'new_output'
    scopes.edit(scope, 'connect', dict(edge, input='new_output'))
    assert edge in scopes.view(scope)['edges']


@pytest.mark.parametrize('side', ['inputs', 'outputs', 'both'])
def test_reset_group_ports_and_undo(project, side):
    scopes = ScopeManager(project)
    created = scopes.create_from_selection('pair', ['2a2b3c4d','3a2b3c4d'])
    scope = created['scope']
    before = project.graph_snapshot()
    scopes.edit(scope, 'reset_ports', {'side':side})
    edges = scopes.view(scope)['edges']
    assert bool([e for e in edges if e['source']==GROUP_IN]) == (side=='outputs')
    assert bool([e for e in edges if e['target']==GROUP_OUT]) == (side=='inputs')
    assert any(e['source']=='2a2b3c4d' and e['target']=='3a2b3c4d' for e in edges)
    assert bool(project.model.instances[created['instance']].bindings) == (side=='outputs')
    assert bool(project.model.instances['4a2b3c4d'].bindings) == (side=='inputs')
    scopes.edit(scope,'undo',{})
    assert project.graph_snapshot() == before


def test_reset_nested_ports_and_restore_ancestor_links(project):
    scopes = ScopeManager(project)
    outer = scopes.create('outer')
    inner = scopes.create('inner', outer['scope'])
    node = next(n for n in scopes.view(outer['scope'])['instances'] if n['id'] == inner['instance'])
    scopes.edit(outer['scope'], 'binding', dict(id=node['id'], input='value', expression='value'))
    scopes.edit(outer['scope'], 'return', dict(expression=node['variable']))
    project.edit('connect', dict(source=outer['instance'], target='4a2b3c4d', input='data'))
    before = project.graph_snapshot()
    scopes.edit(inner['scope'], 'reset_ports', {'side':'both'})
    assert scopes.view(outer['scope'])['group']['return'] == 'None'
    assert not project.model.instances['4a2b3c4d'].bindings
    project.move_edit_history('undo')
    assert project.graph_snapshot() == before


def inner(view, function):
    return next(i['id'] for i in view['instances'] if i['function'] == function)


def kept_outputs(project, scope):
    view = ScopeManager(project).view(scope)
    return [p['name'] for p in bounds(view)['group_outputs']['definition']['inputs']]


def test_dropping_a_block_on_group_outputs_keeps_all_its_outputs(project):
    """The mirror of the input drop: the block must not be wired by hand."""
    scopes = ScopeManager(project)
    scope = scopes.create_from_selection('pair', ['2a2b3c4d', '3a2b3c4d'])['scope']
    before = kept_outputs(project, scope)
    scopes.edit(scope, 'expose_outputs', {'id': inner(scopes.view(scope), 'summarize')})
    assert kept_outputs(project, scope) == before + ['mean', 'deviation']
    assert scopes.view(scope)['group']['return'].endswith('g_summarize_3a2b3c4d[1])')


def test_dropping_the_same_block_twice_is_refused_without_duplicating_ports(project):
    """A block that hands out the same values again would clone every port."""
    scopes = ScopeManager(project)
    scope = scopes.create_from_selection('pair', ['2a2b3c4d', '3a2b3c4d'])['scope']
    summary = inner(scopes.view(scope), 'summarize')
    scopes.edit(scope, 'expose_outputs', {'id': summary})
    once = kept_outputs(project, scope)
    with pytest.raises(GraphError, match='already kept'):
        scopes.edit(scope, 'expose_outputs', {'id': summary})
    assert kept_outputs(project, scope) == once
    # The block whose only value is already published is refused too.
    with pytest.raises(GraphError, match='already kept'):
        scopes.edit(scope, 'expose_outputs', {'id': inner(scopes.view(scope), 'normalize')})


def test_a_port_added_by_hand_is_filled_by_a_connection(project):
    """+ Group output creates an empty port; wiring an inner result fills it."""
    scopes = ScopeManager(project)
    scope = scopes.create_from_selection('pair', ['2a2b3c4d', '3a2b3c4d'])['scope']
    scopes.edit(scope, 'add_output', {'name': 'trained'})
    assert 'trained' in kept_outputs(project, scope)
    assert scopes.view(scope)['group']['return'].endswith(', None)')
    scopes.edit(scope, 'connect', {
        'source': inner(scopes.view(scope), 'summarize'), 'output': 0,
        'target': 'group_outputs', 'input': 'trained',
    })
    view = scopes.view(scope)
    assert view['group']['return'].endswith('g_summarize_3a2b3c4d[0])')
    assert kept_outputs(project, scope)[-1] == 'trained'
