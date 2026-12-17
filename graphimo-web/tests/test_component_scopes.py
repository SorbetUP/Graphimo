import json
import pytest
from graphimo_core.extensions import Components
from graphimo_core.source import GraphError


def test_migrate_and_resolve_components(tmp_path):
    parent = tmp_path / 'BodyPart'
    a, b = parent / 'Alpha', parent / 'Beta'
    a.mkdir(parents=True)
    old = a / 'byhand.pytorch.library.json'
    values = {'Linear(4, 8)': {'name': 'Linear', 'args': '4, 8'}}
    old.write_text(json.dumps(values))
    shared = Components(parent)
    shared.update('byhand.pytorch', {'Loss': {'name': 'Loss'}})
    roots = {'Project · BodyPart': parent / '.components'}
    first, second = Components(a, roots), Components(b, roots)
    assert first.entries('byhand.pytorch') == {**values, 'Loss': {'name': 'Loss'}}
    assert not old.exists()
    assert json.loads(next(a.glob('*.bak')).read_text()) == values
    first.update('byhand.pytorch', {'Loss': {'name': 'local'}})
    assert first.entries('byhand.pytorch')['Loss']['name'] == 'local'
    assert second.entries('byhand.pytorch') == {'Loss': {'name': 'Loss'}}
    assert not Components(tmp_path / 'RECIST').entries('byhand.pytorch')
    with pytest.raises(GraphError):
        first.update('../escape', values)
    old.write_text('{"Loss":{"name":"original"}}')
    with pytest.raises(GraphError):
        first.entries('byhand.pytorch')
    assert old.exists()
