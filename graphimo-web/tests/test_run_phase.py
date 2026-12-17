"""A run says what it is about to do before the kernel has even started."""
import shutil
from pathlib import Path
import pytest
from graphimo_core.project import Project
from graphimo_core.source import GraphError

DEMO = Path(__file__).parents[1] / 'examples' / 'demo.py'
IDS = ['1a2b3c4d', '2a2b3c4d', '3a2b3c4d', '4a2b3c4d']


@pytest.fixture
def project(tmp_path):
    path = tmp_path / 'demo.py'
    shutil.copy(DEMO, path)
    p = Project(path)
    yield p
    p.worker and p.worker.is_alive() and p.worker.join(45)
    p.close()


def test_plan_is_the_execution_order_of_everything_not_valid(project):
    assert project.plan() == IDS
    assert project.plan(force=True) == IDS


def test_plan_reruns_connected_branches_even_if_cached(project):
    project.state['1a2b3c4d']['status'] = 'valid'
    project.state['2a2b3c4d']['status'] = 'valid'
    for node in IDS:
        project.state[node]['status'] = 'valid'
    assert project.plan(IDS[1]) == IDS[1:]
    assert project.plan(IDS[1], cascade=False) == [IDS[1]]
    assert project.plan(IDS[0]) == IDS


def test_plan_of_a_single_block_pulls_the_upstream_it_needs(project):
    assert project.plan('3a2b3c4d') == ['1a2b3c4d', '2a2b3c4d', '3a2b3c4d']
    project.state['1a2b3c4d']['status'] = 'valid'
    assert project.plan('3a2b3c4d') == ['2a2b3c4d', '3a2b3c4d']


def test_plan_of_a_block_that_cannot_run_refuses_before_running(project):
    project.model.instances['1a2b3c4d'].disabled = True
    with pytest.raises(GraphError):
        project.plan('1a2b3c4d')
    assert not project.busy
    assert project.plan() == []


def test_the_view_tells_what_the_run_is_doing_from_the_first_millisecond(project):
    project.run()
    assert project.busy, 'the run must be visible before the kernel is up'
    assert project.phase == 'starting the Python kernel'
    assert project.queued == IDS
    view = project.view()
    assert view['phase'] == 'starting the Python kernel'
    assert view['queued'] == IDS
    assert view['busy'] is True
    project.worker.join(45)
    assert not project.worker.is_alive()
    assert not project.notice, project.notice
    assert all(x['status'] == 'valid' for x in project.state.values()), project.state
    done = project.view()
    assert done['phase'] == ''
    assert done['queued'] == []
    assert done['busy'] is False


def test_a_second_run_says_it_is_running_without_the_kernel_wait(project):
    project.run()
    project.worker.join(45)
    project.run(force=True)
    assert project.phase == 'running'
    project.worker.join(45)
    assert project.view()['phase'] == ''


def test_cascade_stops_at_failed_block_and_reports_failure(project):
    project.edit('binding', {'id': IDS[1], 'input': 'scale', 'expression': '1/0'})
    project.run(IDS[0])
    project.worker.join(45)
    assert not project.busy
    assert project.state[IDS[0]]['status'] == 'valid'
    assert project.state[IDS[1]]['status'] == 'error'
    assert [l['node'] for l in project.logs if l['kind'] == 'node_start'] == IDS[:2]
    assert project.logs[-1]['text'] == 'Run failed'


def test_kernel_samples_are_optional_bounded_and_saved(project, monkeypatch):
    from graphimo_core import experiments
    kernel = project.kernel
    monkeypatch.setattr(kernel, 'resources', lambda: {'cpu_seconds': 2, 'rss': 1048576})
    kernel.start_sampling()
    for _ in range(1200):
        kernel.sample(final=True)
    assert len(kernel.finish_sampling()) <= 512
    key = project.run(IDS[0], cascade=False)
    project.worker.join(30)
    assert project.state[IDS[0]]['status'] == 'valid'
    assert experiments.series(project, key)['Kernel · RSS (MiB)'][-1][1] == 1
    def missing():
        raise OSError('unsupported device')
    monkeypatch.setattr(kernel, 'resources', missing)
    key = project.run(IDS[0], cascade=False)
    project.worker.join(30)
    assert experiments.read(project, key)['status'] == 'completed'
    assert 'resources' not in experiments.read(project, key)
