"""The iteration caption: what a rerun changed, and what it cost."""
from graphimo_core import iteration


def item(text, **extra):
    return {'text/plain': text, **extra}


def test_digest_is_stable_and_ignores_volatile_keys():
    first = [item('42'), item('', **{'_display_id': 'abc', 'image/png': 'AAAA'})]
    second = [item('42'), item('', **{'_display_id': 'zzz', 'image/png': 'AAAA'})]
    assert iteration.digest(first) == iteration.digest(second)


def test_digest_moves_when_the_output_moves():
    assert iteration.digest([item('42')]) != iteration.digest([item('43')])


def test_digest_of_nothing_is_named():
    assert iteration.digest([]) == 'empty'
    assert iteration.digest(None) == 'empty'


def test_digest_sees_a_new_mime_type_and_new_count():
    assert iteration.digest([item('x')]) != iteration.digest([item('x'), item('y')])
    assert iteration.digest([item('x')]) != iteration.digest([item('x', **{'image/png': 'A'})])


def test_a_block_never_run_says_nothing_rather_than_unchanged():
    result = iteration.diff([])
    assert result['changed'] is None
    assert result['runs'] == 0
    assert iteration.caption(result) is None


def test_one_run_is_not_a_comparison():
    result = iteration.diff([{'id': 'a', 'digest': 'x', 'seconds': 1.0}])
    assert result['changed'] is None
    assert result['why'] == 'first run'
    assert result['runs'] == 1
    assert iteration.caption(result) == '×1 · 1.00 s'


def test_legacy_records_without_a_fingerprint_are_skipped_not_guessed():
    history = [
        {'id': 'old', 'seconds': 9.0},
        {'id': 'a', 'digest': 'x', 'seconds': 1.5, 'signature': 's1'},
        {'id': 'b', 'digest': 'y', 'seconds': 1.2, 'signature': 's1'},
    ]
    result = iteration.diff(history)
    assert result['runs'] == 3
    assert result['changed'] is True
    assert result['previous_id'] == 'a'


def test_new_outputs_after_editing_the_block_are_credited_to_the_edit():
    history = [
        {'id': 'a', 'digest': 'x', 'seconds': 1.5, 'signature': 's1', 'parents': {'p': '1'}},
        {'id': 'b', 'digest': 'y', 'seconds': 1.2, 'signature': 's2', 'parents': {'p': '1'}},
    ]
    result = iteration.diff(history)
    assert result['changed'] is True
    assert result['why'] == 'mine'
    assert result['delta_seconds'] == -0.3
    assert iteration.caption(result) == '×2 · 1.20 s · changed'
    assert 'after you edited this block' in iteration.tooltip(result)


def test_new_outputs_from_an_untouched_block_are_credited_upstream():
    history = [
        {'id': 'a', 'digest': 'x', 'seconds': 1.0, 'signature': 's1', 'parents': {'p': '1'}},
        {'id': 'b', 'digest': 'y', 'seconds': 1.0, 'signature': 's1', 'parents': {'p': '2'}},
    ]
    result = iteration.diff(history)
    assert result['why'] == 'upstream', result
    assert 'an upstream value moved' in iteration.tooltip(result)


def test_new_outputs_from_identical_code_and_inputs_name_nondeterminism():
    history = [
        {'id': 'a', 'digest': 'x', 'seconds': 1.0, 'signature': 's1', 'parents': {'p': '1'}},
        {'id': 'b', 'digest': 'y', 'seconds': 1.0, 'signature': 's1', 'parents': {'p': '1'}},
    ]
    result = iteration.diff(history)
    assert result['why'] == 'random', result
    assert 'not deterministic' in iteration.tooltip(result)


def test_same_outputs_from_new_code_is_not_nothing():
    history = [
        {'id': 'a', 'digest': 'x', 'seconds': 1.0, 'signature': 's1', 'parents': {'p': '1'}},
        {'id': 'b', 'digest': 'x', 'seconds': 1.0, 'signature': 's2', 'parents': {'p': '1'}},
    ]
    result = iteration.diff(history)
    assert result['changed'] is False
    assert result['why'] == 'source'
    assert result['same_source'] is False


def test_same_outputs_from_same_code_is_unchanged():
    history = [
        {'id': 'a', 'digest': 'x', 'seconds': 1.0, 'signature': 's1'},
        {'id': 'b', 'digest': 'x', 'seconds': 1.0, 'signature': 's1'},
    ]
    result = iteration.diff(history)
    assert result['changed'] is False
    assert result['why'] == 'nothing'
    assert iteration.caption(result) == '×2 · 1.00 s · unchanged'


def test_a_missing_duration_does_not_become_zero():
    result = iteration.diff([
        {'id': 'a', 'digest': 'x'},
        {'id': 'b', 'digest': 'x'},
    ])
    assert result['seconds'] is None
    assert result['delta_seconds'] is None
    assert iteration.caption(result) == '×2 · unchanged'


def test_tooltips_explain_each_verdict():
    assert 'First run' in iteration.tooltip(iteration.diff([{'digest': 'x'}]))
    assert 'No run' in iteration.tooltip(iteration.diff([]))
    assert iteration.tooltip(None) == ''


# Integration: the projection the browser reads, from a real IPykernel. ---------

import shutil
import pytest
from graphimo_core.project import Project

DEMO = __import__('pathlib').Path(__file__).parents[1] / 'examples' / 'demo.py'


@pytest.fixture
def project(tmp_path):
    path = tmp_path / 'test.py'
    shutil.copy(DEMO, path)
    instance = Project(path)
    yield instance
    instance.close()


def run(project, *args, **kwargs):
    project.run(*args, **kwargs)
    project.worker.join(45)
    assert not project.worker.is_alive()
    assert not project.notice, project.notice


def node(project, function):
    return next(n for n in project.view()['instances'] if n['function'] == function)


def test_a_first_run_reports_its_cost_and_no_verdict(project):
    run(project)
    summarize = node(project, 'summarize')
    first = summarize['runtime']['iteration']
    assert first['runs'] == 1
    assert first['changed'] is None, 'one run is not a comparison'
    assert first['caption'].startswith('×1 · ')
    assert first['tooltip'].startswith('First run')


def test_an_unchanged_rerun_says_so_rather_than_nothing(project):
    run(project)
    # A rerun with nothing stale executes nothing: the cache is the engine's
    # answer. `force` is what asks for a second record of the same code.
    run(project, force=True)
    second = node(project, 'summarize')['runtime']['iteration']
    assert second['runs'] == 2
    assert second['changed'] is False, second
    assert second['why'] in ('nothing', 'source'), second
    assert second['caption'].endswith('unchanged')


def test_a_rerun_with_a_new_value_is_reported_as_changed(project):
    run(project)
    normalize = node(project, 'normalize')
    before = normalize['runtime']['iteration']['seconds']
    project.edit('binding', {'id': normalize['id'], 'input': 'scale', 'expression': '2.5'})
    run(project)
    edited = node(project, 'normalize')['runtime']['iteration']
    assert edited['changed'] is True, edited
    assert edited['why'] == 'mine', edited
    assert edited['same_source'] is False, 'the binding changed, so the source did'
    # A downstream block kept its own code: its change came from upstream.
    after = node(project, 'summarize')['runtime']['iteration']
    assert after['changed'] is True, after
    assert after['why'] == 'upstream', after
    assert after['same_source'] is True and after['same_inputs'] is False
    assert after['caption'].endswith('changed')
    assert isinstance(before, float) and after['previous_seconds'] is not None


def test_the_fingerprint_survives_in_the_history_it_is_persisted_with(project):
    run(project)
    run(project, force=True)
    history = node(project, 'summarize')['history']
    assert len(history) == 2
    assert all(h.get('digest') for h in history), history
    assert history[-1]['digest'] == history[-2]['digest'], 'same inputs, same fingerprint'
