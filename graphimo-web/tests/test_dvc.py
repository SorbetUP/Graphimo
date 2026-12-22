import os
import shutil
import subprocess

import pytest

from graphimo_core.addons.dvc import track, materialize


def test_invalid_pointer(tmp_path):
    with pytest.raises(ValueError):
        materialize({'dvc':'../escape'}, tmp_path/'x')


@pytest.mark.skipif(not shutil.which('dvc') or os.getenv('GRAPHIMO_DISABLE_ADDONS') == '1', reason='optional DVC CLI')
def test_dvc_versions(tmp_path):
    subprocess.run(['dvc', 'init', '--no-scm'], cwd=tmp_path, check=True)
    data = tmp_path/'data.bin'
    data.write_bytes(b'a'*1048576)
    first = track(data)
    assert track(data) == first
    data.write_bytes(b'b')
    assert track(data) != first
    restored = materialize(first, tmp_path/'previous')
    assert restored.read_bytes() == b'a'*1048576
    assert data.read_bytes() == b'b'
    with pytest.raises(FileExistsError):
        materialize(first, data)


@pytest.mark.skipif(not shutil.which('dvc') or os.getenv('GRAPHIMO_DISABLE_ADDONS') == '1', reason='optional DVC CLI')
def test_dvc_step_survives_failure(tmp_path):
    from graphimo_core.project import Project
    subprocess.run(['dvc','init','--no-scm'], cwd=tmp_path, check=True)
    (tmp_path/'data.bin').write_bytes(b'old'*100000)
    path = tmp_path/'pipeline.py'
    path.write_text("""# graphimo:node
def ingest():
    from graphimo_core.addons.dvc import track
    track('data.bin', step=5)
    raise RuntimeError('after cache')

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 11111111
    g_ingest_11111111 = ingest()
    pass
    # graphimo:end
""")
    p = Project(path)
    try:
        run = p.run()
        p.worker.join(45)
        assert p.state['11111111']['status'] == 'error'
    finally:
        p.close()
    (tmp_path/'data.bin').write_bytes(b'changed')
    p = Project(path)
    try:
        row, = p.progress('11111111', run)['items']
        pointer = p.snapshot_preview('11111111', row['id'])['outputs'][0]['application/json']
        assert row['step'] == 5
        assert materialize(pointer, tmp_path/'old.bin').read_bytes() == b'old'*100000
    finally:
        p.close()


@pytest.mark.skipif(not shutil.which('dvc') or os.getenv('GRAPHIMO_DISABLE_ADDONS') == '1', reason='optional DVC CLI')
def test_external_file_observer(tmp_path):
    from graphimo_core.project import Project
    import sys
    subprocess.run(['dvc','init','--no-scm'], cwd=tmp_path, check=True)
    (tmp_path/'data.bin').write_bytes(b'old'*100000)
    path = tmp_path/'pipeline.py'
    path.write_text("""# graphimo:node
def transform():
    from pathlib import Path
    Path('trained.bin').write_bytes(Path('data.bin').read_bytes() + b'!')
    return 'trained.bin'

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 11111111
    g_transform_11111111 = transform()
    pass
    # graphimo:end
""")
    subprocess.run([sys.executable,'-IS',path.name], cwd=tmp_path, check=True)
    expected = (tmp_path/'trained.bin').read_bytes()
    (tmp_path/'trained.bin').unlink()
    p = Project(path)
    try:
        p.persist('observers.json',{'transform':{'dvc':{'inputs':['data.bin'],'outputs':['trained.bin']}}})
        run = p.run()
        p.worker.join(60)
        assert p.state['11111111']['status']=='valid', p.logs
        rows = p.progress('11111111',run)['items']
        assert len(rows)==2, p.logs
        pointers = [p.snapshot_preview('11111111',r['id'])['outputs'][0]['application/json'] for r in rows]
        assert [x['phase'] for x in pointers]==['input','output']
        attachment = p.snapshot_preview('11111111',rows[1]['id'])['attachment']
        assert attachment['name'] == 'trained.bin.dvc'
        other = tmp_path/'standalone'
        other.mkdir()
        native = other/attachment['name']
        p.store.materialize(p.store.get(attachment['id']), native)
        subprocess.run(['dvc','checkout',native.name],cwd=other,check=True)
        assert (other/'trained.bin').read_bytes() == expected
        from fastapi.testclient import TestClient
        from graphimo_core.canvases import Canvases
        from graphimo_core.server import create_app
        shelf = Canvases(tmp_path, 1024**2)
        target = shelf.change('create', 'Results')
        client = TestClient(create_app(p, 'key', collection=shelf), headers={'x-graphimo-token':'key'})
        data = dict(id='11111111', version=rows[1]['id'], canvas='Results')
        response = client.post('/api/step-resource', json=data)
        assert response.is_success, response.text
        pointer = target / response.json()['path']
        assert response.json()['run'] == run
        assert client.post('/api/step-resource', json=data).json() == response.json()
        subprocess.run(['dvc','checkout',pointer.name],cwd=pointer.parent,check=True)
        assert pointer.with_suffix('').read_bytes() == expected
        pointer.write_text('local edit')
        assert client.post('/api/step-resource', json=data).status_code == 400
        assert pointer.read_text() == 'local edit'
        client.close()
        cached = p.run()
        p.worker.join(30)
        from graphimo_core.experiments import read
        assert read(p,cached)['planned'] == []
        version = p.state['11111111']['version']
        (tmp_path/'trained.bin').unlink()
        p.restore('11111111', version)
        assert p.state['11111111']['historical']
        missing = p.run()
        p.worker.join(45)
        assert read(p,missing)['planned'] == ['11111111']
        assert (tmp_path/'trained.bin').read_bytes() == expected
        (tmp_path/'data.bin').write_bytes(b'changed')
        updated = p.run()
        p.worker.join(45)
        assert read(p,updated)['planned'] == ['11111111']
        assert (tmp_path/'trained.bin').read_bytes() == b'changed!'
        (tmp_path/'trained.bin').write_bytes(b'next')
        assert materialize(pointers[1],tmp_path/'older.bin').read_bytes()==expected
    finally:
        p.close()


@pytest.mark.skipif(not shutil.which('dvc') or os.getenv('GRAPHIMO_DISABLE_ADDONS') == '1', reason='optional DVC CLI')
def test_remote_across_independent_projects(tmp_path):
    remote = tmp_path/'shared'
    remote.mkdir()
    for name in ('producer', 'consumer'):
        root = tmp_path/name
        root.mkdir()
        subprocess.run(['dvc','init','--no-scm'], cwd=root, check=True)
        subprocess.run(['dvc','remote','add','shared',str(remote)], cwd=root, check=True)
    data = tmp_path/'producer'/'model.bin'
    data.write_bytes(os.urandom(1048576))
    pointer = track(data, remote='shared')
    dest = tmp_path/'consumer'/'prior.bin'
    assert materialize(pointer, dest, remote='shared').read_bytes() == data.read_bytes()
    with pytest.raises(FileExistsError):
        materialize(pointer, dest, remote='shared')
    assert dest.read_bytes() == data.read_bytes()


@pytest.mark.skipif(not shutil.which('dvc'), reason='optional DVC CLI')
def test_project_dvc_action(tmp_path):
    from graphimo_core.addons.dvc import project_action
    subprocess.run(['dvc','init','--no-scm'], cwd=tmp_path, check=True)
    file = tmp_path / 'data.bin'
    file.write_bytes(b'original')
    project_action(tmp_path, dict(operation='track', path='data.bin'))
    restore = dict(operation='restore', path='data.bin.dvc')
    with pytest.raises(FileExistsError):
        project_action(tmp_path, restore)
    file.unlink()
    project_action(tmp_path, restore)
    assert file.read_bytes() == b'original'
