"""Opt-in DVC pointers for existing repositories. Store the returned dict as a step or result."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import tempfile


id = "dvc"
action = "DVC"
action_location = "settings"
web_dir = Path(__file__).parent / "dvc" / "web"

observer_example = {'inputs':['data.csv'], 'outputs':['model.bin']}


def _run(root, *args):
    if os.getenv('GRAPHIMO_DISABLE_ADDONS') == '1':
        raise RuntimeError('Addons disabled')
    subprocess.run(['dvc', *args], cwd=root, check=True, capture_output=True)


def track(path, *, step=None, remote=None):
    """Update a local .dvc pointer, leaving the workspace data in place."""
    if step is not None and type(step) is not int:
        raise ValueError('Expected integer step')
    import yaml
    path = Path(path).resolve(strict=True)
    _run(path.parent, 'add', '--no-relink', '--', path.name)
    output, = yaml.safe_load(Path(str(path)+'.dvc').read_text())['outs']
    pointer = {'dvc': output['md5'], 'name': path.name, 'bytes': output.get('size')}
    if remote:
        _run(path.parent, 'push', '-r', remote, '--', path.name + '.dvc')
        pointer['remote'] = remote
    if step is not None:
        from IPython.display import display
        display({'application/json': pointer}, raw=True, metadata={'graphimo':{'step':step}})
    return pointer


def materialize(pointer, destination, *, remote=None):
    """Restore to a new path. Only contact a remote explicitly selected by the caller."""
    digest = pointer['dvc']
    if not re.fullmatch(r'[0-9a-f]{32}(?:\.dir)?', digest):
        raise ValueError('Invalid DVC pointer')
    dest = Path(destination).absolute()
    if os.path.lexists(dest):
        raise FileExistsError(dest)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/'value.dvc'
        stage.write_text(f'outs:\n- md5: {digest}\n  hash: md5\n  path: value\n')
        if remote:
            _run(tmp, 'fetch', '-r', remote, 'value.dvc')
        _run(tmp, 'checkout', 'value.dvc')
        (Path(tmp)/'value').rename(dest)
    return dest


@contextmanager
def observe_call(args, *, inputs=(), outputs=(), remote=None):
    """Track only explicitly configured workspace paths. Never replace a live file."""
    root = Path.cwd().resolve()
    def capture(paths, phase):
        from ..kernel_support import publish_file
        import sys
        for index, name in enumerate(paths):
            try:
                path = (root/name).resolve(strict=True)
                relative = path.relative_to(root)
                if not relative.parts or any(part.startswith('.') for part in relative.parts):
                    raise ValueError('Expected a project data path')
                pointer = track(path, remote=remote)
                pointer.update(path=relative.as_posix(), phase=phase)
                # Keep the native pointer beside the metadata, never a second data blob.
                sidecar = Path(str(path) + '.dvc')
                step = index if phase == 'output' else -index-1
                filename = sidecar.name if re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}', sidecar.name) else 'resource.dvc'
                publish_file(step, filename, lambda stream: stream.write(sidecar.read_bytes()), data=pointer)
            except Exception as exc:
                print(f'DVC {phase} {name}: {exc}', file=sys.stderr)
    if not all(isinstance(paths,(list,tuple)) for paths in (inputs,outputs)):
        raise ValueError('Expected lists of DVC paths')
    capture(inputs, 'input')
    yield
    capture(outputs, 'output')


def cache_key(root, *, inputs=(), outputs=(), remote=None):
    """Cheap local file identity. A directory cannot be verified from its own mtime."""
    stamps = {}
    for name in inputs:
        path = (root/name).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('Unverified input tree')
        stat = path.stat()
        stamps[name] = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    return stamps


def output_key(root, *, inputs=(), outputs=(), remote=None):
    """Outputs acquire their identity only after a successful call."""
    return cache_key(root, inputs=outputs) if outputs else None


def project_action(root, data):
    """Operate only on explicit project files in an existing DVC repository."""
    import yaml
    operation = data['operation']
    path = root / data['path']
    if path.resolve() != path or not path.is_relative_to(root) or not path.is_file() or any(
            part.startswith('.') for part in path.relative_to(root).parts):
        raise ValueError('Choose an existing relative project file')
    if operation == 'track':
        if path.suffix in ('.dvc', '.py') or Path(str(path)+'.dvc').is_symlink():
            raise ValueError('Choose a data file')
        return track(path)
    if path.suffix != '.dvc':
        raise ValueError('Select a .dvc file')
    output, = yaml.safe_load(path.read_text())['outs']
    name = output['path']
    if name != path.stem or name.startswith('.') or (path.parent/name).is_symlink():
        raise ValueError('Expected a single, adjacent data file')
    if operation == 'restore':
        materialize({'dvc':output['md5']}, path.parent/name)
    elif operation in ('fetch', 'push'):
        _run(path.parent, operation, '--', path.name)
    else:
        raise ValueError('Unknown DVC action')
    return {'path':str(path.relative_to(root))}
