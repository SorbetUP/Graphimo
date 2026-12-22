"""Exercise the real package manager only in a disposable virtualenv."""
import os
from pathlib import Path
import subprocess
import sys
import venv
import zipfile

import filelock


def test_local_wheel_lifecycle(tmp_path):
    env = tmp_path / 'env'
    venv.EnvBuilder(with_pip=True).create(env)
    python = env / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    for version in ('1.0', '1.1'):
        wheel = tmp_path / f'graphimo_fixture-{version}-py3-none-any.whl'
        info = f'graphimo_fixture-{version}.dist-info/'
        with zipfile.ZipFile(wheel, 'w') as archive:
            archive.writestr('graphimo_fixture.py', 'id = "fixture"')
            archive.writestr(info+'WHEEL', 'Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
            archive.writestr(info+'METADATA', f'Metadata-Version: 2.1\nName: graphimo-fixture\nVersion: {version}\n')
            archive.writestr(info+'entry_points.txt', '[graphimo.addons]\nfixture = graphimo_fixture:id\n')
            archive.writestr(info+'RECORD', ''.join(name+',,\n' for name in archive.namelist()+[info+'RECORD']))
    script = """
from graphimo_core.addon_packages import manage
from importlib.metadata import version, PackageNotFoundError
from pathlib import Path
import sys
assert Path(sys.prefix).resolve() == Path('env').resolve()
for wheel in sorted(Path.cwd().glob('*.whl')):
    action = dict(operation='install', wheel=str(wheel))
    approved = manage(action)
    try:
        manage(dict(action, approved={}))
    except ValueError:
        pass
    else:
        raise AssertionError('Changed plan not rejected')
    manage(dict(action, approved=approved))
    assert version('graphimo-fixture') == approved['version']
action = dict(operation='uninstall', name='graphimo-fixture')
manage(dict(action, approved=manage(action)))
try:
    version('graphimo-fixture')
except PackageNotFoundError:
    pass
else:
    raise AssertionError('Still installed')
"""
    paths = [Path(__file__).parents[1], Path(filelock.__file__).parents[1]]
    subprocess.run([python, '-c', script], cwd=tmp_path, check=True,
                   env=dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, paths))))
