import os
import time
import pytest
from fastapi.testclient import TestClient
from graphimo_core.canvases import Canvases
from graphimo_core.source import GraphError


def test_collection(tmp_path, monkeypatch):
    monkeypatch.setenv('GRAPHIMO_DISABLE_ADDONS', '1')
    shelf = Canvases(tmp_path, 1024**2)
    for i in range(130):
        shelf.change('create', f'Automation/{i}')
    start = time.perf_counter()
    assert len(list(shelf.names())) == 130
    print('list ms', (time.perf_counter()-start)*1000)
    assert not list(tmp_path.rglob('artifact_metadata.sqlite3'))
    for invalid in ['../bad', '/bad', 'Automation/0/child', '.git', 'a//b']:
        with pytest.raises(GraphError):
            shelf.change('create', invalid)
    with TestClient(shelf.serve()) as client:
        client.headers['x-graphimo-token'] = client.get('/api/bootstrap').json()['token']
        assert client.get('/api/addons').json() == []
        assert client.get('/api/canvases').json()['active'] == 'Automation/0'
        assets = shelf.assets
        first = shelf.active
        assert first.kernel.manager is None
        ref = first.store.put_bytes(b'abc')
        first.edit('add', {'function':'example'})
        first.busy = True
        try:
            preview = client.get('/api/canvases/preview', params={'name':'Automation/1'})
            assert preview.json()['source'] == (tmp_path/'Automation/1/main.py').read_text()
            assert shelf.active is first and first.busy
            assert client.get('/api/canvases/preview', params={'name':'../outside'}).status_code == 400
            assert 'Automation/0' in client.get('/api/canvases').json()['running']
            opened = client.post('/api/canvases', json=dict(op='open', name='Automation/1'))
            assert opened.status_code == 200, opened.text
            assert shelf.pool[first.viewport_id][0] is first and first.busy
            back = client.post('/api/canvases', json=dict(op='open', name='Automation/0'),
                               headers={'x-graphimo-token': opened.json()['token']})
            assert back.status_code == 200, back.text
            client.headers['x-graphimo-token'] = back.json()['token']
        finally:
            first.busy = False
        clone = shelf.change('duplicate','Automation/0','Archive/copy')
        blob = next(p for p in first.store.blobs.rglob('*') if p.is_file())
        assert os.path.samefile(blob, clone/blob.relative_to(first.root))
        start = time.perf_counter()
        response = client.post('/api/canvases', json=dict(op='open',name='Archive/copy'))
        assert response.is_success, response.text
        print('open ms', (time.perf_counter()-start)*1000)
        assert client.get('/api/state').status_code == 401
        assert shelf.assets is assets
        assert shelf.active.viewport_id != first.viewport_id
        assert shelf.active.store.read_bytes(shelf.active.store.get(ref.artifact_id)) == b'abc'
        shelf.active.edit('undo', {})
        assert first.path.read_text() != shelf.active.path.read_text()
        moved = shelf.change('move', 'Automation/0', 'Archive/original')
        assert (moved/'.canvas-id').read_text() == first.viewport_id
        assert len(list(tmp_path.rglob('artifact_metadata.sqlite3'))) == 3


def test_adopt_preserves_source_and_undo(tmp_path):
    shelf = Canvases(tmp_path, 1024**2)
    folder = shelf.change('create', 'Legacy')
    (folder / '.canvas-id').unlink()
    path = (folder / 'main.py').rename(folder / 'analysis.py')
    original = path.read_bytes()
    from graphimo_core.project import Project
    old = Project(path)
    old.edit('add', {'function':'example'})
    old.close()
    with pytest.raises(GraphError):
        shelf.change('import', 'Legacy/missing.py')
    shelf.change('import', 'Legacy/analysis.py')
    with TestClient(shelf.serve()):
        assert shelf.active.path == path
        shelf.active.edit('undo', {})
        assert path.read_bytes() == original


def test_independent_canvases_share_only_immutable_content(tmp_path):
    shelf = Canvases(tmp_path, 1024**2)
    shelf.activate(shelf.change('create', 'One'))
    a = shelf.active.store
    ref = a.put_bytes(b'common')
    shelf.activate(shelf.change('create', 'Two'))
    b = shelf.active.store
    source = tmp_path / 'input'
    source.write_bytes(b'common')
    b.put_file(source)
    source.write_bytes(b'edited')
    digest = a._digest(b'common')
    assert a._blob_path(digest).samefile(b._blob_path(digest))
    assert b.gc()['bytes_reclaimed'] == 0
    assert a.read_bytes(ref) == b'common'
    assert a.gc()['bytes_reclaimed'] == 6
    shelf.active.close()


def test_library_follows_folder_ancestry(tmp_path):
    shelf = Canvases(tmp_path, 1024**2)
    for name in ['A/One', 'A/Sub/Two', 'B/Other']:
        shelf.change('create', name)
    with TestClient(shelf.serve()) as client:
        def select(name):
            client.headers['x-graphimo-token'] = client.get('/api/bootstrap').json()['token']
            assert client.post('/api/canvases',json=dict(op='open', name=name)).is_success
            client.headers['x-graphimo-token'] = client.get('/api/bootstrap').json()['token']
        select('A/One')
        params = dict(name='example', scope='Project · A')
        assert client.post('/api/library/save', json=params).is_success
        select('A/Sub/Two')
        assert client.get('/api/library').json()['Project · A'] == ['example']
        select('B/Other')
        assert 'Project · A' not in client.get('/api/library').json()
        assert client.post('/api/library/add', json=params).status_code == 400


def test_shared_import_and_independent_copy(tmp_path, monkeypatch):
    import subprocess
    import sys
    from graphimo_core import experiments
    monkeypatch.setenv('GRAPHIMO_DISABLE_ADDONS', '1')
    shelf = Canvases(tmp_path, 1024**2)
    a, b = [shelf.change('create', 'BodyPart/' + n) for n in ('Alpha', 'Beta')]
    lib = tmp_path / 'BodyPart/.components'
    lib.mkdir()
    module = lib / 'preprocess.py'
    original = 'def preprocess():\n    return 17\n'
    module.write_text(original)
    with TestClient(shelf.serve()) as client:
        for folder in (a, b):
            client.headers['x-graphimo-token'] = client.get('/api/bootstrap').json()['token']
            assert client.post('/api/canvases',json=dict(op='open', name='BodyPart/' + folder.name)).is_success
            client.headers['x-graphimo-token'] = client.get('/api/bootstrap').json()['token']
            response = client.post('/api/library/add', json=dict(name='preprocess', scope='Project · BodyPart', linked=True))
            assert response.is_success, response.text
        project = shelf.active
        ident = response.json()['id']

        def run(value):
            project.run()
            project.worker.join(30)
            assert project.state[ident]['ports'][0]['text'] == str(value), project.notice
        run(17)
        run_id = project.read_json('run-head.json', None)
        copy = shelf.change('duplicate', 'BodyPart/Alpha', 'Independent')
        stamp = module.stat().st_mtime_ns
        module.write_text(original.replace('17', '23'))
        os.utime(module, ns=(stamp, stamp))
        run(23)
        assert experiments.read(project, run_id, True)['files']['shared_preprocess.py'] == original
        for folder, expected in ((a, 23), (b, 23), (copy, 17)):
            code = 'import main; assert main.preprocess() == ' + str(expected)
            subprocess.run([sys.executable, '-S', '-c', code], cwd=folder, check=True)
        with pytest.raises(GraphError, match='shared import'):
            shelf.change('move', 'BodyPart/Alpha', 'Elsewhere/Alpha')


def test_switch_waits_for_inflight_preview(tmp_path):
    import asyncio

    async def scenario():
        shelf = Canvases(tmp_path, 1024**2)
        release = asyncio.Event()
        calls = []

        async def app(scope, receive, send):
            calls.append(scope['path'])
            if scope['path'] == '/api/snapshot':
                await release.wait()

        shelf.app = app
        def post(path):
            return asyncio.create_task(shelf(dict(path=path, type='http', method='POST'), None, None))
        read = post('/api/snapshot')
        await asyncio.sleep(0)
        switch = post('/api/canvases')
        await asyncio.sleep(0)
        assert not switch.done()
        release.set()
        await asyncio.gather(read, switch)
        assert calls == ['/api/snapshot', '/api/canvases']
        assert shelf.requests == 0

    asyncio.run(scenario())
