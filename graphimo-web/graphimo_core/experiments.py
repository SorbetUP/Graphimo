"""Small run manifests refer to existing immutable artifacts and result versions."""
import ast
import difflib
import json
import re
import time
from .source import GraphError
from .groups import shared_module


def frozen_files(root, source):
    """Only share files referenced by the generated frozen reader and matching its digest."""
    for digest in set(re.findall(r"^    # frozen experiments ([a-f0-9]{64})$", source, re.M)):
        from .artifact_store import LocalArtifactStore
        name = f"resources/experiments/{digest}.json"
        path = root / name
        if path.resolve() != path or not path.is_file() or LocalArtifactStore._file_digest(path) != digest:
            raise GraphError(f"Missing or modified experiment data: {name}")
        yield name


def frozen_reader(project, name, payload):
    if len(payload) <= 32768:
        return f'def {name}():\n    import json\n    return json.loads({payload!r})'
    digest = project.hash(payload)
    path = project.root / 'resources' / 'experiments' / (digest + '.json')
    if path.resolve() != path:
        raise GraphError('Linked data directory')
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        project.store._atomic_write(path, payload.encode())
    source = f"""def {name}():
    # frozen experiments {digest}
    import hashlib, json
    from pathlib import Path
    raw = (Path(__file__).resolve().parent / 'resources/experiments/{digest}.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != '{digest}':
        raise ValueError('Experiment data changed')
    return json.loads(raw)"""
    list(frozen_files(project.root, source))
    return source


LOCAL_RUNS = """def local_experiments():
    # Local query. Run this block to refresh. Share the runs folder with the program.
    import json
    from pathlib import Path
    script = Path(__file__).resolve()
    directory = script.parent / '.graphimo' / script.stem / 'runs'
    if not directory.is_dir():
        raise FileNotFoundError(f'Local run history unavailable: {directory}')
    rows = []
    for path in directory.glob('*.json'):
        try:
            row = json.loads(path.read_text(encoding='utf-8'))
            if (isinstance(row, dict) and row.get('id') == path.stem
                    and row.get('status') != 'running' and isinstance(row.get('started'), (int, float))):
                rows.append(row)
        except (OSError, ValueError):
            continue
    return sorted(rows, key=lambda row: row['started'])
"""


def sources(project):
    files = project.graph_snapshot()['files']
    for definition in project.model.definitions.values():
        if definition.source_path:
            path = project.root / definition.source_path
            if not shared_module(project.root, path):
                path = path.resolve()
            if path.is_relative_to(project.root) and path.is_file():
                files[str(path.relative_to(project.root))] = path.read_text()
    files[project.path.name] = project.model.source
    return files


def begin(project, run_id, target, force, parallel, cascade, files, *, group=None):
    def store(value, kind):
        return project.store.put_bytes(value, kind=kind).artifact_id

    snapshot = project.graph_snapshot()
    index = {name: store(text.encode(), 'run-file') for name, text in files.items()}
    canvas = {k: snapshot[k] for k in ('layout', 'groups')}
    canvas['managed'] = sorted(snapshot['files'])
    canvas['addons'] = {}
    imports = {node.module for text in files.values() for node in ast.walk(ast.parse(text))
               if isinstance(node, ast.ImportFrom)}
    for sidecar in (project.meta / 'metablocks').glob('*.json'):
        if not re.fullmatch(r'[a-f0-9]{12}\.json', sidecar.name):
            continue
        raw = sidecar.read_bytes()
        function = json.loads(raw).get('function', '')
        if not function.isidentifier() or f'graphimo_models.{function}' not in imports:
            continue
        canvas['addons'][sidecar.name] = store(raw, 'run-addon')
        module = f'graphimo_models/{function}.py'
        path = project.root / module
        if module not in index and path.is_file() and path.resolve().is_relative_to(project.root):
            index[module] = store(path.read_bytes(), 'run-file')
    layouts = project.read_json('meta_layout.json', {})
    canvas['meta_layout'] = {name[:-5]: layouts.get(name[:-5], {}) for name in canvas['addons']}
    canvas_id = store(json.dumps(canvas, sort_keys=True).encode(), 'run-canvas')
    source_id = store(json.dumps(index, sort_keys=True).encode(), 'run-index')
    data = dict(id=run_id, started=time.time(), entry=project.path.name, source=source_id,
                canvas=canvas_id, parent=project.read_json('run-head.json', None),
                controls=project.controls.copy(), target=target, force=force, parallel=parallel,
                cascade=cascade, planned=list(project.queued), status='running')
    if getattr(project, 'observers', None) is not None:
        data['observers'] = project.observers
    if group:
        data['group'] = group
        if project.variants and project.variants['batch']:
            data['variant'] = dict(index=project.variants['index'], total=len(project.variants['cases']),
                                   fresh=project.variants['fresh'])
    project.persist(f'runs/{run_id}.json', data)
    project.persist('run-head.json', run_id)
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
        def load(key):
            return project.store.read_bytes(project.store.get(key))
        files = json.loads(load(data['source']))
        if 'canvas' in data:
            files = {name: load(key).decode() for name, key in files.items()}
            data['view'] = json.loads(load(data['canvas']))
        data['files'] = files
    return data


def recent(project):
    head = project.read_json("run-head.json", None)
    paths = (project.meta / 'runs').glob('*.json')
    rows = []
    for path in paths:
        if not re.fullmatch('[a-f0-9]{8,32}', path.stem):
            continue
        try:
            data = read(project, path.stem)
            if data['id'] != path.stem or type(data['started']) not in (int, float):
                raise ValueError('Malformed run')
        except (GraphError, OSError, ValueError, KeyError, TypeError):
            # Leave damaged files intact and keep the remaining history usable.
            continue
        item = {k: data.get(k) for k in ('id', 'started', 'status', 'parent', 'canvas', 'name', 'note', 'group', 'controls', 'variant')}
        item['current'] = path.stem == head
        item['metrics'] = sorted({key for _, step in project.run_steps.get(path.stem, ())
                                  for key in step.get('metrics', {})})
        rows.append(item)
    return sorted(rows, key=lambda row: row['started'], reverse=True)


def annotate(project, run_id, fields, expected):
    with project.lock, project.writer:
        record = read(project, run_id)
        if record['status'] in ('running', 'unfinished'):
            raise GraphError('Run has not finished')
        for key, value in fields.items():
            if key not in ('name', 'note', 'group') or not isinstance(value, str) or len(value) > 4096:
                raise GraphError('Invalid run annotation')
            if record.get(key) != expected.get(key):
                raise GraphError('Annotation changed. Reload the run.')
            record[key] = value.strip()
        project.persist(f'runs/{run_id}.json', record)
        return {k: record[k] for k in fields}


def compare(project, earlier, later):
    a, b = [read(project, key, True) for key in (earlier, later)]

    def changes(left, right):
        return {k: [left.get(k), right.get(k)] for k in sorted(left.keys() | right.keys())
                if left.get(k) != right.get(k)}

    left, right = a.get('results', {}), b.get('results', {})
    files = list(changes(a['files'], b['files']))
    patch = []
    remaining = 64000
    for name in files:
        before = a['files'].get(name, '')
        after = b['files'].get(name, '')
        if len(before) + len(after) > 250000:
            patch.append(f'{name} (too large for inline diff)')
            continue
        lines = difflib.unified_diff(before.splitlines(), after.splitlines(),
                                     'earlier/'+name, 'later/'+name, lineterm='')
        for line in lines:
            remaining -= len(line)+1
            if remaining < 0:
                patch.append('… diff truncated')
                break
            patch.append(line)
        if remaining < 0:
            break
    return dict(patch='\n'.join(patch), canvas=sorted(changes(a.get('view', {}), b.get('view', {}))),
                status=[a['status'], b['status']], files=files,
                observers=changes(a.get('observers', {}), b.get('observers', {})),
                controls=changes(a['controls'], b['controls']),
                blocks={k: changes(left.get(k, {}), right.get(k, {}))
                        for k in sorted(left.keys() | right.keys())})


def archive(project, run_id, *, workspace=False):
    """Export recorded Python only, without modifying or executing the open canvas."""
    from io import BytesIO
    from pathlib import Path
    from zipfile import ZipFile, ZIP_DEFLATED
    record = read(project, run_id, True)
    buffer = BytesIO()
    with ZipFile(buffer, 'w', ZIP_DEFLATED) as out:
        for name in frozen_files(project.root, record['files'].get(record['entry'], '')):
            out.write(project.root / name, name)
        for name, source in record['files'].items():
            if Path(name).is_absolute() or '..' in Path(name).parts or '\\' in name or ':' in name:
                raise GraphError('Invalid source path')
            out.writestr(name, source)
        if workspace:
            if 'view' not in record or record['entry'] != project.path.name:
                raise GraphError('Missing canvas snapshot')
            base = f'.graphimo/{project.path.stem}/'
            view = record['view']
            if 'observers' in record:
                out.writestr(base + 'observers.json', json.dumps(record['observers']))
            for name, value in [('layout', view['layout']), ('group_layout', view['groups']),
                                ('meta_layout', view.get('meta_layout', {})), ('controls', record['controls'])]:
                out.writestr(base + name + '.json', json.dumps(value))
            for name, key in view['addons'].items():
                if not re.fullmatch(r'[a-f0-9]{12}\.json', name):
                    raise GraphError('Invalid addon path')
                out.writestr(base + 'metablocks/' + name, project.store.read_bytes(project.store.get(key)))
        elif any('graphimo_core.controls' in text for text in record['files'].values()):
            controls = Path(__file__).with_name('controls.py').read_text()
            out.writestr('graphimo_core/controls.py', controls + f"\n_VALUES.update({record['controls']!r})\n")
    return buffer.getvalue()


def checkout(project, run_id, revision, restore_results=False, *, expected_head=...):
    # Only managed files and captured addon modules participate in checkout.
    with project.lock, project.writer:
        project.check_idle()
        project.check_disk()
        project.check_edit_revision('source', {'revision': revision})
        if expected_head is not ... and project.read_json('run-head.json', None) != expected_head:
            raise GraphError('Run history changed. Refresh History before branching.')
        run = read(project, run_id, True)
        if 'view' not in run or run['entry'] != project.path.name:
            raise GraphError('Missing canvas snapshot')
        view = run['view']
        files = run['files']
        source = files.pop(run['entry'])
        list(frozen_files(project.root, source))
        managed = {name: files.pop(name) for name in view['managed']}
        extra = {}
        if 'observers' in run:
            settings = str((project.meta/'observers.json').relative_to(project.root))
            extra[settings] = json.dumps(run['observers'], sort_keys=True, allow_nan=False)
        for name, key in view['addons'].items():
            if not re.fullmatch(r'[a-f0-9]{12}\.json', name):
                raise GraphError('Invalid addon path')
            raw = project.store.read_bytes(project.store.get(key)).decode()
            function = json.loads(raw)['function']
            if not function.isidentifier():
                raise GraphError('Invalid addon function')
            module = f'graphimo_models/{function}.py'
            if module in files:
                extra[module] = files.pop(module)
            elif module not in managed:
                raise GraphError('Missing addon module')
            extra[str((project.meta/'metablocks'/name).relative_to(project.root))] = raw
        if view.get('meta_layout'):
            layouts = project.read_json('meta_layout.json', {})
            layouts.update(view['meta_layout'])
            extra[str((project.meta/'meta_layout.json').relative_to(project.root))] = json.dumps(layouts)
        for name, text in files.items():
            path = project.root / name
            if not shared_module(project.root, path):
                path = path.resolve()
            if not path.is_relative_to(project.root) or not path.is_file() or path.read_text() != text:
                raise GraphError(f'Imported source differs: {name}')
        before = project.graph_snapshot()
        before['branch'] = project.branch_state(extra)
        target = dict(source=source, files=managed, layout=view['layout'], groups=view['groups'],
                      branch=dict(controls=run['controls'], parent=run_id, extra=extra))
        before['branch']['expected'] = project.branch_digest(target['branch'])
        with project.checkout_transaction(target):
            project.record_edit(before)
        restored, skipped = [], {}
        if restore_results:
            for ident in project.model.order():
                result = run.get('results', {}).get(ident, {})
                if result.get('status') != 'valid' or not result.get('restorable') or result.get('historical'):
                    skipped[ident] = 'No current saved value'
                    continue
                try:
                    project.restore(ident, result['version'])
                    if project.state[ident].get('historical'):
                        skipped[ident] = 'Historical only: inputs or code differ'
                    else:
                        restored.append(ident)
                except Exception as exc:
                    skipped[ident] = str(exc)
        return dict(parent=run_id, restored=restored, skipped=skipped)


def series(project, run_id):
    """Reuse step metrics and numeric, single-axis XY displays. Never load pickled values."""
    import math
    record = read(project, run_id)
    curves = {}
    samples = record.get('resources', [])
    if samples:
        start = samples[0]['cpu_seconds']
        curves['Kernel · RSS (MiB)'] = {r['elapsed']:r['rss']/1048576 for r in samples}
        curves['Kernel · CPU time (s)'] = {r['elapsed']:r['cpu_seconds']-start for r in samples}
        for row in samples:
            for label, value in row.get('accelerators', {}).items():
                curves.setdefault('Kernel · System ' + label, {})[row['elapsed']] = value
        for key, label in [('ram_available', 'System available RAM (MiB)'), ('cpu_pct', 'CPU (%)'), ('threads', 'Threads'), ('read_bytes', 'Process reads (bytes)'), ('write_bytes', 'Process writes (bytes)')]:
            values = {r['elapsed']:r[key] for r in samples if key in r}
            if values:
                curves['Kernel · '+label] = values
    for ident, row in project.run_steps.get(run_id, ()):
        for name, value in row.get('metrics', {}).items():
            curves.setdefault(f'{ident} · {name}', {})[row['step']] = value
    for ident, result in record.get('results', {}).items():
        if result['status'] != 'valid' or result.get('historical') or not result.get('version'):
            continue
        try:
            outputs = project.snapshot_preview(ident, result['version'])['outputs']
        except (GraphError, OSError, ValueError):
            continue
        for index, output in enumerate(outputs):
            plot = output.get('application/vnd.plotly.v1+json')
            if isinstance(plot, dict):
                layout = plot.get('layout', {})
                if not isinstance(layout, dict):
                    continue
                axes = [layout.get(k, {}) for k in ('xaxis','yaxis')]
                if any(not isinstance(axis, dict) or axis.get('type','linear') != 'linear'
                       or axis.get('autorange') == 'reversed' for axis in axes):
                    continue
                labels = [a.get('title','') for a in axes]
                traces = plot.get('data')
            else:
                data = output.get('application/json')
                if not isinstance(data, dict):
                    continue
                labels = [data.get(k,'') for k in ('x_label','y_label','x_unit','y_unit')]
                traces = [data]
            if not isinstance(traces, list):
                continue
            for number, trace in enumerate(traces):
                if not isinstance(trace, dict) or trace.get('type','scatter') not in ('scatter','scattergl'):
                    continue
                if trace.get('xaxis','x') != 'x' or trace.get('yaxis','y') != 'y':
                    continue
                x, y = trace.get('x'), trace.get('y')
                if not isinstance(x, list) or not isinstance(y, list) or not x or len(x) != len(y):
                    continue
                if not all(type(v) in (int,float) and abs(v) <= 1e308 and math.isfinite(v) for seq in (x,y) for v in seq):
                    continue
                if any(a >= b for a,b in zip(x,x[1:])):
                    continue
                label = json.dumps([trace.get('name',number), *labels], sort_keys=True, ensure_ascii=False)
                curves[f'{ident} · XY {index+1} {label}'] = dict(zip(x,y))
    return {key: list(points.items()) for key,points in curves.items()}
