import os
import shutil
import subprocess

import pytest

from graphimo_web.addons.dvc import track, materialize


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
    from graphimo_web.project import Project
    subprocess.run(['dvc','init','--no-scm'], cwd=tmp_path, check=True)
    (tmp_path/'data.bin').write_bytes(b'old'*100000)
    path = tmp_path/'pipeline.py'
    path.write_text("""# graphimo:node
def ingest():
    from graphimo_web.addons.dvc import track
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
