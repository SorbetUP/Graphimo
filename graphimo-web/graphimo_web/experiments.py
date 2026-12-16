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


def begin(project, run_id, target, force, parallel, cascade):
    files = sources(project)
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
