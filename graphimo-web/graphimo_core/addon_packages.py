"""Explicit management of trusted, local addon wheels in the server virtualenv."""
from configparser import ConfigParser
from email.parser import BytesParser
import hashlib
from importlib import metadata
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from filelock import FileLock

GROUPS = ('graphimo.addons',)


def manage(data):
    from packaging.requirements import Requirement
    from packaging.specifiers import SpecifierSet
    from packaging.utils import canonicalize_name, parse_wheel_filename
    from packaging.version import Version
    from packaging.tags import sys_tags

    if sys.prefix == sys.base_prefix:
        raise ValueError('Package changes require a virtual environment')
    action = data['operation']
    if action not in ('install', 'uninstall'):
        raise ValueError('Unsupported package action')
    with FileLock(Path(sys.prefix) / '.graphimo-packages.lock', timeout=1):
        wheel = None
        digest = ''
        if action == 'install':
            wheel = Path(data['wheel']).expanduser()
            if not wheel.is_absolute() or not wheel.is_file():
                raise ValueError('Choose an absolute local .whl path')
            name, version, _, tags = parse_wheel_filename(wheel.name)
            if not tags.intersection(sys_tags()):
                raise ValueError('Incompatible platform or Python version')
            content = wheel.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            from io import BytesIO
            with zipfile.ZipFile(BytesIO(content)) as archive:
                folder, = [p[:-8] for p in archive.namelist() if p.endswith('.dist-info/METADATA')]
                info = BytesParser().parsebytes(archive.read(folder + 'METADATA'))
                entries = ConfigParser(interpolation=None)
                entries.read_string(archive.read(folder + 'entry_points.txt').decode())
                if not any(entries.has_section(group) and entries.items(group) for group in GROUPS):
                    raise ValueError('Wheel has no Graphimo addon')
            if canonicalize_name(info['Name']) != name or Version(info['Version']) != version:
                raise ValueError('Inconsistent package metadata')
            if '.'.join(map(str, sys.version_info[:3])) not in SpecifierSet(info.get('Requires-Python', '')):
                raise ValueError('Python version unsupported')
            for requirement in map(Requirement, info.get_all('Requires-Dist', [])):
                if requirement.marker and not requirement.marker.evaluate():
                    continue
                try:
                    valid = not requirement.url and metadata.version(requirement.name) in requirement.specifier
                except metadata.PackageNotFoundError:
                    valid = False
                if not valid:
                    raise ValueError(f'Install this dependency separately first: {requirement}')
        else:
            name = canonicalize_name(data['name'], validate=True)
            version = None
        if name in ('graphimo', 'graphimo-core', 'graphimo-web'):
            raise ValueError('Protected package')
        try:
            old = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            old = None
        if old and not Path(old.locate_file('')).resolve().is_relative_to(Path(sys.prefix).resolve()):
            raise ValueError('Package is outside this virtual environment')
        if old and not any(ep.group in GROUPS for ep in old.entry_points):
            raise ValueError('Existing package is not an addon')
        if not old and not wheel:
            raise ValueError('Addon is not installed')
        if old:
            for dist in metadata.distributions():
                for req in map(Requirement, dist.requires or ()):
                    if canonicalize_name(req.name) != name or (req.marker and not req.marker.evaluate()):
                        continue
                    if version is None or version not in req.specifier:
                        raise ValueError(f'Required by {dist.name}: {req}')
        plan = dict(operation=action, package=name, installed=old.version if old else None,
                    version=str(version) if version else None, sha256=digest, environment=sys.prefix)
        if 'approved' not in data:
            return plan
        if data['approved'] != plan:
            raise ValueError('Package changed. Review again.')
        uv = shutil.which('uv')
        command = ([uv, 'pip', action, '--offline', '--python', sys.executable] if uv else
                   [sys.executable, '-I', '-m', 'pip', '--disable-pip-version-check', action])
        with tempfile.TemporaryDirectory() as tmp:
            if wheel:
                stage = Path(tmp) / wheel.name
                stage.write_bytes(content)
                command.extend(['--no-deps', '--no-index', str(stage)])
            else:
                command.extend([name] if uv else ['-y', name])
            result = subprocess.run(command, cwd=tmp, capture_output=True, text=True, timeout=120)
            if result.returncode:
                raise ValueError(result.stderr[-1200:] or 'Package change failed')
        return plan


def change_folder(data):
    """Registration is per user, never inferred from an opened project."""
    import json
    from .addons import local_folders
    from .project import atomic_text

    path = Path.home() / '.graphimo' / 'addon-folders.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock', timeout=1):
        folders = local_folders()
        folder = data['folder']
        if data['operation'] == 'add':
            candidate = Path(folder).expanduser()
            if not candidate.is_absolute():
                raise ValueError('Enter an absolute addon folder')
            candidate = candidate.resolve(strict=True)
            info = json.loads((candidate / 'manifest.json').read_text(encoding='utf-8'))
            if not isinstance(info, dict) or not info.get('id') or not info.get('entrypoint'):
                raise ValueError('Expected an addon manifest with id and entrypoint')
            if str(candidate) not in folders:
                folders.append(str(candidate))
        elif data['operation'] == 'remove':
            folders.remove(folder)
        else:
            raise ValueError('Unknown folder operation')
        atomic_text(path, json.dumps(folders))
        return folders
