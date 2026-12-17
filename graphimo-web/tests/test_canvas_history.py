import subprocess
import sys
from fastapi.testclient import TestClient
from graphimo_web.new import TEMPLATE
from graphimo_web.project import Project
from graphimo_web.server import create_app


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
