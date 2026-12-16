"""Opt-in DVC pointers for existing repositories. Store the returned dict as a step or result."""
import os
from pathlib import Path
import re
import subprocess
import tempfile


def _run(root, *args):
    if os.getenv('GRAPHIMO_DISABLE_ADDONS') == '1':
        raise RuntimeError('Addons disabled')
    subprocess.run(['dvc', *args], cwd=root, check=True, capture_output=True)


def track(path, *, step=None):
    """Update a local .dvc pointer, leaving the workspace data in place."""
    if step is not None and type(step) is not int:
        raise ValueError('Expected integer step')
    import yaml
    path = Path(path).resolve(strict=True)
    _run(path.parent, 'add', '--no-relink', '--', path.name)
    output, = yaml.safe_load(Path(str(path)+'.dvc').read_text())['outs']
    pointer = {'dvc': output['md5'], 'name': path.name, 'bytes': output.get('size')}
    if step is not None:
        from IPython.display import display
        display({'application/json': pointer}, raw=True, metadata={'graphimo':{'step':step}})
    return pointer


def materialize(pointer, destination):
    """Check out a cached version to a new path in the same DVC repository."""
    digest = pointer['dvc']
    if not re.fullmatch(r'[0-9a-f]{32}(?:\.dir)?', digest):
        raise ValueError('Invalid DVC pointer')
    dest = Path(destination).absolute()
    if os.path.lexists(dest):
        raise FileExistsError(dest)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/'value.dvc'
        stage.write_text(f'outs:\n- md5: {digest}\n  hash: md5\n  path: value\n')
        _run(tmp, 'checkout', 'value.dvc')
        (Path(tmp)/'value').rename(dest)
    return dest
