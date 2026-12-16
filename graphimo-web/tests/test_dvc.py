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
