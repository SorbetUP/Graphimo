"""Small run manifests refer to existing immutable artifacts and result versions."""
import json
import re
import time
from .source import GraphError


def sources(project):
    files = project.graph_snapshot()['files']
    for definition in project.model.definitions.values():
        if definition.source_path:
            path = (project.root / definition.source_path).resolve()
            if path.is_relative_to(project.root) and path.is_file():
                files[str(path.relative_to(project.root))] = path.read_text()
    files[project.path.name] = project.model.source
    return files


def begin(project, run_id, target, force, parallel, cascade, files):
    ref = project.store.put_bytes(json.dumps(files, sort_keys=True).encode(), kind='run-source')
    data = dict(id=run_id, started=time.time(), entry=project.path.name, source=ref.artifact_id,
                controls=project.controls.copy(), target=target, force=force, parallel=parallel,
                cascade=cascade, planned=list(project.queued), status='running')
    project.persist(f'runs/{run_id}.json', data)
    return data


def finish(project, data, status):
    results = {}
    for ident, runtime in project.state.items():
        version = runtime.get('version')
        entry = dict(status=runtime['status'], version=version,
                     historical=bool(runtime.get('historical')))
        if version:
            result = next((r for r in reversed(project.history.get(ident, [])) if r['id'] == version), {})
            entry.update({k: result.get(k) for k in ('digest','signature','parents','seconds','restorable','run_id')})
        if runtime.get('reason'):
            entry['reason'] = str(runtime['reason'])[-2000:]
        results[ident] = entry
    data.update(status=status, finished=time.time(), results=results)
    project.persist(f"runs/{data['id']}.json", data)


def read(project, run_id, include_source=False):
    if not isinstance(run_id, str) or not re.fullmatch('[a-f0-9]{8,32}', run_id):
        raise GraphError('Invalid run ID')
    data = project.read_json(f'runs/{run_id}.json', None)
    if not data:
        raise GraphError('Run manifest unavailable')
    if data['status'] == 'running' and project.active_run != run_id:
        data['status'] = 'unfinished'
    if include_source:
        data['files'] = json.loads(project.store.read_bytes(project.store.get(data['source'])))
    return data


def recent(project):
    paths = sorted((project.meta / 'runs').glob('*.json'), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    return [{k: data[k] for k in ('id', 'started', 'status')}
            for path in paths[:50] if re.fullmatch('[a-f0-9]{8,32}', path.stem)
            for data in [read(project, path.stem)]]


def compare(project, earlier, later):
    a, b = [read(project, key, True) for key in (earlier, later)]

    def changes(left, right):
        return {k: [left.get(k), right.get(k)] for k in sorted(left.keys() | right.keys())
                if left.get(k) != right.get(k)}

    left, right = a.get('results', {}), b.get('results', {})
    return dict(status=[a['status'], b['status']], files=list(changes(a['files'], b['files'])),
                controls=changes(a['controls'], b['controls']),
                blocks={k: changes(left.get(k, {}), right.get(k, {}))
                        for k in sorted(left.keys() | right.keys())})


def archive(project, run_id):
    """Export recorded Python only, without modifying or executing the open canvas."""
    from io import BytesIO
    from pathlib import Path
    from zipfile import ZipFile, ZIP_DEFLATED
    record = read(project, run_id, True)
    buffer = BytesIO()
    with ZipFile(buffer, 'w', ZIP_DEFLATED) as out:
        for name, source in record['files'].items():
            if Path(name).is_absolute() or '..' in Path(name).parts or '\\' in name or ':' in name:
                raise GraphError('Invalid source path')
            out.writestr(name, source)
        if any('graphimo_web.controls' in text for text in record['files'].values()):
            controls = Path(__file__).with_name('controls.py').read_text()
            out.writestr('graphimo_web/controls.py', controls + f"\n_VALUES.update({record['controls']!r})\n")
    return buffer.getvalue()
