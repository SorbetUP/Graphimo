"""Small scriptable client for the same API as the browser.

Example: with Graphimo running locally, GraphimoClient().state().
The client executes no code in a separate Python environment.
"""
from __future__ import annotations
import json, time
from urllib.request import Request, urlopen

class GraphimoClient:
    def __init__(self, base='http://127.0.0.1:8765'):
        self.base=base.rstrip('/')
        self.token=self._request('bootstrap')['token']
    def _request(self, path, data=None):
        headers={'Accept': 'application/json'}
        if hasattr(self, 'token'):
            headers['X-Graphimo-Token']=self.token
        raw=None if data is None else json.dumps(data).encode()
        if raw is not None:
            headers['Content-Type']='application/json'
        with urlopen(Request(self.base+'/api/'+path, data=raw, headers=headers), timeout=120) as r:
            return json.load(r)
    def state(self):
        return self._request('state')
    def edit(self, op, **args):
        return self._request('edit/'+op, args)
    def run(self, ident=None, force=False, parallel=False):
        return self._request('run', {'id': ident, 'force': force, 'parallel': parallel})
    def wait(self, timeout=600):
        deadline=time.monotonic()+timeout
        while time.monotonic() < deadline:
            state=self.state()
            if not state['busy']:
                return state
            time.sleep(.25)
        raise TimeoutError('Graphimo is still busy')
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

    def annotate(self, run_id, **fields):
        record = self.experiment(run_id)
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

    def checkout(self, run_id, revision, *, restore_results=False):
        """Branch from a recorded graph. Restore individual outputs separately."""
        return self._request('experiments/checkout', dict(run_id=run_id, revision=revision, restore_results=restore_results))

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


class Canvas:
    """Versioned edits for trusted agents sharing a local Graphimo session."""

    def __init__(self, actor, port=8770):
        self.actor = actor
        self._client = GraphimoClient(f'http://127.0.0.1:{int(port)}')
        self.read()

    def wait(self, timeout=600):
        return self._client.wait(timeout)

    def read(self):
        snapshot = self._client._request('canvas')
        self.session = snapshot['session']
        self.revision = snapshot['graph']['revision']
        return snapshot

    def apply(self, action, **payload):
        """HTTP 409 means another writer committed first. Never retry blindly."""
        reply = self._client._request('canvas', {
            'actor': self.actor, 'session': self.session, 'revision': self.revision,
            'action': action, 'payload': payload,
        })
        self.revision = reply['revision']
        return reply['result']

    def model(self, ident):
        return self._client._request('meta/view', {'id': ident})

    def group(self, scope):
        return self._client._request('group/view', {'scope': scope})

    def save_model(self, view, source):
        return self.apply('meta/edit/save_model', id=view['id'], revision=view['revision'],
                          file_hash=view['file_hash'], source=source)
