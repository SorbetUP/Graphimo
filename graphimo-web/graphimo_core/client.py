"""Small scriptable client for the same API as the browser.

Example: with Graphimo running locally, GraphimoClient().state().
The client executes no code in a separate Python environment.
"""
from __future__ import annotations
import json
import time
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError

class GraphimoClient:
    def __init__(self, base='http://127.0.0.1:8765'):
        self.base=base.rstrip('/')
        boot=self._request('bootstrap')
        self.token=boot['token']
        self.canvas_id=boot.get('canvas')
    def _request(self, path, data=None):
        headers={'Accept': 'application/json'}
        if hasattr(self, 'token'):
            headers['X-Graphimo-Token']=self.token
        if getattr(self, 'canvas_id', None):
            headers['X-Graphimo-Canvas']=self.canvas_id
        raw=None if data is None else json.dumps(data).encode()
        if raw is not None:
            headers['Content-Type']='application/json'
        try:
            with urlopen(Request(self.base+'/api/'+path, data=raw, headers=headers), timeout=120) as r:
                body = json.load(r)
        except HTTPError as exc:
            # Keep the HTTP status and response body available to programmatic callers.
            if exc.code in (400, 409) and hasattr(exc.fp, 'peek'):
                try:
                    detail = json.loads(exc.fp.peek(2048)).get('detail')
                    if isinstance(detail, str):
                        exc.msg = detail[:320]
                except (ValueError, AttributeError, OSError):
                    pass
            raise
        if path == 'canvases' and isinstance(body, dict):
            if body.get('token'):
                self.token = body['token']
            if body.get('canvas'):
                self.canvas_id = body['canvas']
        return body
    def state(self):
        return self._request('state')
    def edit(self, op, **args):
        return self._request('edit/'+op, args)
    def run(self, ident=None, force=False, parallel=False):
        return self._request('run', {'id': ident, 'force': force, 'parallel': parallel})
    def wait(self, timeout=600, *, compact=False):
        deadline=time.monotonic()+timeout
        while time.monotonic() < deadline:
            if not self._request('canvas?mode=head')['graph']['busy']:
                state = self._request('canvas?mode=brief')['graph'] if compact else self.state()
                if not state['busy']:
                    return state
            time.sleep(.25)
        raise TimeoutError('Graphimo is still busy')
    def remote(self):
        """Storage and compute providers from addons, and recent remote jobs."""
        return self._request('remote')

    def remote_run(self, provider, *, files=(), **options):
        return self._request('remote/run', dict(provider=provider, options=options, files=list(files)))

    def remote_job(self, ident):
        return self._request('remote/job/'+ident)

    def remote_cancel(self, ident):
        return self._request('remote/cancel', dict(id=ident))

    def storage_push(self, provider, name=None):
        return self._request('remote/push', dict(provider=provider, name=name))

    def storage_list(self, provider):
        return self._request('remote/files/'+provider)['names']

    def storage_pull(self, provider, name):
        return self._request('remote/pull', dict(provider=provider, name=name))

    def history(self, ident, run_id=None):
        """Iterate newest first, including marked intermediate displays."""
        before = None
        while True:
            page = self._request('history', dict(id=ident, before=before, run_id=run_id))
            yield from reversed(page['items'])
            before = page['before']
            if not before:
                return

    def experiment(self, run_id, *, source=False):
        return self._request('experiment', dict(run_id=run_id, source=source))

    def experiments(self):
        return self._request('experiments')

    def lineage(self, run_id=None):
        """Yield parents newest first, starting at run_id or the current branch tip."""
        rows = {r['id']: r for r in self.experiments()}
        if run_id is None:
            run_id = next((r['id'] for r in rows.values() if r.get('current')), None)
        while run_id:
            if run_id not in rows:
                raise ValueError(f'Missing or cyclic experiment: {run_id}')
            row = rows.pop(run_id)
            yield row
            run_id = row.get('parent')

    def annotate(self, run_id, *, expected=None, **fields):
        record = self.experiment(run_id) if expected is None else expected
        return self._request('experiments/annotate', dict(run_id=run_id, fields=fields,
                             expected={k:record.get(k) for k in fields}))

    def query(self, text='', *, group=None, status=None, source=False):
        """Filter summaries locally and fetch full manifests only for matches."""
        for row in self.experiments():
            if group is not None and row['group'] != group or status and row['status'] != status:
                continue
            if text.casefold() in ' '.join(str(v or '') for v in row.values()).casefold():
                yield self.experiment(row['id'], source=source)

    def variants(self, ident, cases, *, group=None):
        """Each case starts from the original bindings. Callables receive the previous manifest.
        The final variant remains on the canvas. Undo steps back through edits.
        """
        import uuid
        group = group or uuid.uuid4().hex
        previous = None
        state = self.state()
        revision = state['revision']
        original = next(row['bindings'] for row in state['instances'] if row['id'] == ident)
        for case in cases:
            inputs = case(previous) if callable(case) else case
            reply = self._request('experiments/variant', dict(
                id=ident, inputs=inputs, revision=revision, bindings=original, group=group))
            revision = reply['revision']
            self.wait()
            key = reply['run_id']
            previous = self.experiment(key)
            yield previous
            if previous['status'] != 'completed':
                return

    def checkout(self, run_id, revision, *, restore_results=False, expected_head=...):
        """Pass the previously observed head to reject intervening runs."""
        payload = dict(run_id=run_id, revision=revision, restore_results=restore_results)
        if expected_head is not ...:
            payload['expected_head'] = expected_head
        return self._request('experiments/checkout', payload)

    def series(self, run_id):
        return self._request('experiments/series', dict(run_id=run_id))

    def compare_runs(self, earlier, later):
        return self._request('experiments/compare', dict(earlier=earlier, later=later))

    def steps(self, ident, run_id, *, follow=False, poll=.25):
        """Yield compact step records in order. Follow stops on completion or interruption."""
        offset = None
        while True:
            page = self._request('progress', dict(id=ident, run_id=run_id, offset=offset))
            yield from page['items']
            offset = page['offset']
            if page['more']:
                continue
            if not follow or not page['running']:
                return
            time.sleep(max(.05, poll))

    def values(self, ident, version):
        """Read JSON displays from any step or successful result, without executing Python."""
        return [o['application/json'] for o in self.snapshot(ident, version)['outputs']
                if 'application/json' in o]

    def snapshot(self, ident, version):
        return self._request('snapshot', dict(id=ident, version=version))

    def compare(self, ident, earlier, later):
        from .iteration import diff
        rows = {r['id']: r for r in self.history(ident) if r['id'] in (earlier, later)}
        if any(not rows.get(key, {}).get('digest') for key in (earlier, later)):
            raise ValueError('Comparison requires two saved results with fingerprints')
        return diff([rows[earlier], rows[later]])

    def restore(self, ident, version):
        return self._request('restore', {'id': ident, 'version': version})
    def interrupt(self):
        return self._request('interrupt', {})

    def canvases(self):
        return self._request('canvases')

    def open_canvas(self, name):
        reply = self._request('canvases', {'op': 'open', 'name': name})
        if reply.get('token'):
            self.token = reply['token']
        return reply

    def create_canvas(self, name, source=None):
        payload = {'op': 'create', 'name': name}
        if source is not None:
            payload['source'] = source
        reply = self._request('canvases', payload)
        if reply.get('token'):
            self.token = reply['token']
        return reply

    def duplicate_canvas(self, name, target):
        return self._request('canvases', {'op': 'duplicate', 'name': name, 'target': target})

    def move_canvas(self, name, target):
        return self._request('canvases', {'op': 'move', 'name': name, 'target': target})

    def layout(self, positions=None, *, id=None, x=None, y=None, width=None, height=None, role=None):
        if positions is not None:
            return self._request('layout', {'positions': positions, 'revision': self.state()['revision']})
        payload = {'id': id, 'x': x, 'y': y}
        if role is not None:
            payload['role'] = role
        if width is not None:
            payload['width'] = width
        if height is not None:
            payload['height'] = height
        return self._request('layout', payload)

    def auto_layout(self):
        return self._request('layout/auto', {})

    def meta_create(self, dialect, name, options=None, parent=None, x=80, y=80):
        return self._request('meta/create', {
            'dialect': dialect, 'name': name, 'options': options or {},
            'parent': parent, 'x': x, 'y': y,
        })

    def outputs(self, ident=None):
        instances = self.state()['instances']
        if ident is not None:
            return next(inst['runtime'] for inst in instances if inst['id'] == ident)
        return {inst['id']: inst['runtime'] for inst in instances}

    def errors(self):
        return {
            inst['id']: inst['runtime'].get('error') or inst['runtime'].get('reason')
            for inst in self.state()['instances']
            if inst['runtime'].get('status') == 'error'
        }

    def images(self, ident):
        import base64
        runtime = self.outputs(ident)
        return [
            base64.b64decode(item['image/png'])
            for item in runtime.get('outputs', ())
            if 'image/png' in item
        ]

    def metrics(self, ident, run_id, *, follow=False, poll=0.25):
        """Yield live metric dicts emitted by graphimo_core.log_metric() or step displays."""
        for step in self.steps(ident, run_id, follow=follow, poll=poll):
            if step.get('metrics'):
                yield {'step': step.get('step'), 'metrics': step['metrics']}

    def sweep(self, ident, *, param='seed', values=(0, 1, 2), group=None):
        """Run one block across multiple parameter values and aggregate numeric metrics."""
        import statistics
        cases = [{param: v} for v in values]
        runs = list(self.variants(ident, cases, group=group))
        collected = {}
        for rec in runs:
            if rec.get('status') != 'completed':
                continue
            metric_dict = {}
            rt = self.outputs(ident)
            for out in rt.get('outputs', ()):
                data = out.get('application/json')
                if isinstance(data, dict):
                    metric_dict.update(data)
            step_rows = list(self.metrics(ident, rec['id']))
            if step_rows:
                metric_dict.update(step_rows[-1]['metrics'])
            for key, val in metric_dict.items():
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    collected.setdefault(key, []).append(float(val))
        summary = {}
        for key, vals in collected.items():
            summary[key] = {
                'mean': statistics.fmean(vals),
                'std': statistics.stdev(vals) if len(vals) > 1 else 0.0,
                'min': min(vals),
                'max': max(vals),
                'n': len(vals),
            }
        return {'param': param, 'values': list(values), 'runs': runs, 'summary': summary}


class Canvas:
    """Versioned edits for trusted agents sharing a local Graphimo session."""

    def __init__(self, actor, port=8770):
        self.actor = actor
        self._client = GraphimoClient(f'http://127.0.0.1:{int(port)}')
        self._snapshot("canvas?mode=head")

    def wait(self, timeout=600, *, compact=False):
        return self._client.wait(timeout, compact=compact)

    def read(self):
        return self._snapshot('canvas')

    def brief(self, query='', *, source=False):
        """Read signatures, status and bindings. A connection is [source ID, output index].
        A name fragment or instance ID filters results and searches libraries.
        Like read(), this explicitly adopts the returned revision.
        """
        params = urlencode(dict(mode='brief', q=query, source=int(source)))
        snapshot = self._snapshot('canvas?' + params)
        if 'blocks' not in snapshot['graph']:
            raise RuntimeError('Restart Graphimo to enable compact reads')
        return snapshot['graph']

    def create(self, source, *, role='function', x=80, y=80):
        """Create one new Python function and instance, refusing name collisions."""
        if not self._compact:
            raise RuntimeError('Restart Graphimo before using guarded creation')
        return self.apply('edit/upsert_node', source=source, role=role, create_only=True, x=x, y=y)['id']

    def reuse(self, name, *, scope=None, linked=False, role='function', x=80, y=80):
        """Reuse a canvas definition, or insert a component from an explicit library scope."""
        if not self._compact:
            raise RuntimeError('Restart Graphimo before using component reuse')
        if scope is None:
            if linked:
                raise ValueError('Specify a project library scope for a shared import')
            return self.apply('edit/add', function=name, role=role, x=x, y=y)['id']
        return self.apply('library/add', name=name, scope=scope, linked=linked, role=role, x=x, y=y)['id']

    def connect(self, source, target, input, *, output=0, replace=False):
        """Refuse to replace an input expression or wire unless explicitly requested."""
        if not self._compact:
            raise RuntimeError('Restart Graphimo before using guarded connections')
        return self.apply('edit/connect', source=source, target=target, input=input,
                          output=output, only_empty=not replace)

    def publish(self, name, scope):
        """Save to an explicit library without replacing an existing component."""
        return self.apply('library/save', name=name, scope=scope)

    def _snapshot(self, path):
        snapshot = self._client._request(path)
        self._compact = snapshot.get('compact_api', False)
        self.session = snapshot['session']
        self.head = snapshot.get('head')
        self.revision = snapshot['graph']['revision']
        return snapshot

    def apply(self, action, **payload):
        """Pass role from read()['block_roles'] when creating a Python instance
        with edit/upsert_node or edit/add. Omit for a neutral function.
        HTTP 409 means another writer committed first. Never retry blindly.
        """
        reply = self._client._request('canvas', {
            'actor': self.actor, 'session': self.session, 'revision': self.revision,
            'action': action, 'payload': payload,
        })
        self.revision = reply['revision']
        return reply['result']

    def lineage(self, run_id=None):
        return self._client.lineage(run_id)

    def checkout(self, run_id, *, restore_results=False):
        """Branch only if both the observed graph and run head still match."""
        result = self.apply('experiments/checkout', run_id=run_id, expected_head=self.head,
                            restore_results=restore_results)
        self.head = result['parent']
        return result

    def annotate(self, row, **fields):
        """Use a previously read manifest or lineage row to detect conflicting edits."""
        return self.apply('experiments/annotate', run_id=row['id'], fields=fields,
                          expected={key: row.get(key) for key in fields})

    def model(self, ident):
        return self._client._request('meta/view', {'id': ident})

    def group(self, scope):
        return self._client._request('group/view', {'scope': scope})

    def save_model(self, view, source):
        return self.apply('meta/edit/save_model', id=view['id'], revision=view['revision'],
                          file_hash=view['file_hash'], source=source)

    def layout(self, positions=None, *, id=None, x=None, y=None, width=None, height=None, role=None):
        if positions is not None:
            return self.apply('layout', positions=positions)
        payload = {'id': id, 'x': x, 'y': y}
        if role is not None:
            payload['role'] = role
        if width is not None:
            payload['width'] = width
        if height is not None:
            payload['height'] = height
        return self.apply('layout', **payload)

    def auto_layout(self):
        return self.apply('layout/auto')

    def open_canvas(self, name):
        reply = self._client.open_canvas(name)
        self._snapshot("canvas?mode=head")
        return reply

    def create_canvas(self, name, source=None):
        reply = self._client.create_canvas(name, source=source)
        self._snapshot("canvas?mode=head")
        return reply

    def outputs(self, ident=None):
        return self._client.outputs(ident)

    def errors(self):
        return self._client.errors()

    def images(self, ident):
        return self._client.images(ident)
