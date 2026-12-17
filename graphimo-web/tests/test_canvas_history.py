import subprocess
import sys
from fastapi.testclient import TestClient
from graphimo_core.new import TEMPLATE
from graphimo_core.project import Project
from graphimo_core.server import create_app


def test_portable_history_input(tmp_path):
    path = tmp_path / 'automation.py'
    path.write_text(TEMPLATE)
    p = Project(path)
    with TestClient(create_app(p, 'test'), headers={'x-graphimo-token':'test'}) as c:
        ident = p.edit('add', {'function':'example'})['id']
        p.run(ident)
        p.worker.join(30)
        run_id = p.read_json('run-head.json', None)
        assert run_id and p.state[ident]['status'] == 'valid'
        prior = path.read_text()
        data = dict(runs=[run_id, run_id], revision=p.revision)
        response = c.post('/api/experiments/block', json=data)
        assert response.is_success, response.text
        assert c.post('/api/experiments/block', json=data).status_code == 400
        name = p.model.instances[response.json()['id']].function
        code = f"import runpy; rows=runpy.run_path('automation.py')['{name}'](); assert len(rows)==1 and rows[0]['id']=='{run_id}' and '{ident}' in rows[0]['results']"
        subprocess.run([sys.executable, '-IS', '-c', code], cwd=tmp_path, check=True)
        p.edit('undo', {})
        assert path.read_text() == prior
        p.edit('redo', {})
        assert name in p.model.definitions


def test_frozen_json_moves_with_project(tmp_path):
    import io, zipfile, json, pytest
    from graphimo_core.experiments import frozen_reader
    from graphimo_core.python_export import python_project_archive
    path = tmp_path / 'automation.py'
    path.write_text(TEMPLATE)
    p = Project(path)
    payload = json.dumps(list(range(20000)))
    source = frozen_reader(p, 'history_data', payload)
    assert len(source) < 1000
    path.write_text(source + '\nassert sum(history_data()) == 199990000\n')
    folder = tmp_path / 'portable'
    zipfile.ZipFile(io.BytesIO(python_project_archive(p))).extractall(folder)
    subprocess.run([sys.executable,'-IS',str(folder/path.name)], check=True)
    next((tmp_path/'resources').rglob('*.json')).write_text('[]')
    with pytest.raises(ValueError, match='modified'):
        python_project_archive(p)
    p.close()


def test_local_history_refresh_excludes_current_run(tmp_path):
    path = tmp_path / 'workflow.py'
    path.write_text(TEMPLATE)
    p = Project(path)
    with TestClient(create_app(p, 'test'), headers={'x-graphimo-token':'test'}) as c:
        response = c.post('/api/experiments/block', json=dict(local=True, revision=p.revision))
        ident = response.json()['id']
        for count in (1, 2):
            p.run(ident)
            p.worker.join(30)
            assert p.state[ident]['status'] == 'valid', p.notice
            script = f"import runpy; assert len(runpy.run_path('workflow.py')['local_experiments']()) == {count}"
            subprocess.run([sys.executable,'-IS','-c',script], cwd=tmp_path, check=True)


def test_tampered_frozen_input_cannot_hit_cache(tmp_path):
    import json
    from graphimo_core.experiments import frozen_reader
    from graphimo_core.scopes import ScopeManager
    path = tmp_path / 'workflow.py'
    path.write_text(TEMPLATE)
    p = Project(path)
    try:
        reader = frozen_reader(p, 'dataset', json.dumps(list(range(10000))))
        ident = ScopeManager(p).add_definition('dataset', reader)
        p.run()
        p.worker.join(30)
        assert p.state[ident]['status'] == 'valid'
        version = p.state[ident]['version']
        next((tmp_path/'resources').rglob('*.json')).write_text('[]')
        import pytest
        with pytest.raises(ValueError, match='modified'):
            p.restore(ident, version)
        p.run()
        p.worker.join(30)
        assert p.state[ident]['status'] == 'error'
    finally:
        p.close()
