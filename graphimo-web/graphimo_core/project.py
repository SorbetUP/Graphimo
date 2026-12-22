"""Graph source, execution orchestration and immutable result history."""
from __future__ import annotations
from dataclasses import asdict
from functools import lru_cache
import ast
import json
import threading
import time
import tempfile
import uuid
import os
import copy
import hashlib
import math
import re
from pathlib import Path
from .source import ProjectSource, GraphError
from filelock import FileLock
from .kernel import Kernel
from .edit_history import EditHistory
from . import iteration, experiments
from .artifact_store import LocalArtifactStore
from .outputs import OutputBuffer, Widgets, clean_json, decode_buffers, encode_buffers, with_buffers, MAX_WIDGET_BYTES


def atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as f:
        temp=Path(f.name)
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)

def replace_module_function(module_source, name, source):
    """Replace one marked function span without importing or rewriting its module."""
    try:
        tree=ast.parse(module_source)
        replacement=ast.parse(source)
    except SyntaxError as exc:
        raise GraphError(f'Python syntax: {exc}') from exc
    functions=[item for item in replacement.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if len(replacement.body) != 1 or len(functions) != 1 or functions[0].name != name:
        raise GraphError(f'Block code must contain exactly one function named {name!r}')
    fn=functions[0]
    lines=source.splitlines(keepends=True)
    first=min([fn.lineno]+[item.lineno for item in fn.decorator_list])
    marked=first > 1 and lines[first-2].strip() == '# graphimo:node'
    decorated=any(isinstance(item, ast.Name) and item.id == 'node' or isinstance(item, ast.Attribute) and item.attr == 'node' for item in fn.decorator_list)
    if not marked and not decorated:
        raise GraphError('Block code must keep the # graphimo:node marker or @node decorator')
    current=next((item for item in tree.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name), None)
    if current is None:
        raise GraphError('Editable copy no longer contains the expected function')
    current_first=min([current.lineno]+[item.lineno for item in current.decorator_list])
    start=current_first-1
    module_lines=module_source.splitlines(keepends=True)
    if start > 0 and module_lines[start-1].strip() == '# graphimo:node':
        start-=1
    return ''.join(module_lines[:start]+[source.rstrip('\n')+'\n']+module_lines[current.end_lineno:])

BLOCK_ROLES = ('function', 'source', 'table', 'chart', 'sink')


def block_role(role):
    if role is not None and role not in BLOCK_ROLES:
        raise GraphError('Unknown visual role. Choose ' + ', '.join(BLOCK_ROLES))
    return role


def position(x, y):
    """All canvas scopes use the same finite coordinate contract."""
    x, y = float(x), float(y)
    if not all(math.isfinite(v) and abs(v) < 1_000_000 for v in (x, y)):
        raise GraphError('Invalid coordinates')
    return x, y

def dimension(value, name, minimum, maximum):
    value=float(value)
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise GraphError(f'Invalid {name}')
    return value


@lru_cache(maxsize=256)
def _addon_id(path, mtime_ns, inode):
    # Cache only the identifier, never the source or model state.
    record = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(record, dict) and isinstance(record.get("dialect"), str):
        return record["dialect"]


class Project(EditHistory):
    def __init__(self, path, snapshot_limit=64*1024*1024):
        self.path=Path(path).resolve()
        # A stable opaque identity lets browser-local camera state distinguish
        # two projects with the same filename/name without exposing the path.
        self.viewport_id=hashlib.sha256(str(self.path).encode()).hexdigest()[:20]
        self.root=self.path.parent
        self.meta=self.root/'.graphimo'/self.path.stem
        self.meta.mkdir(parents=True, exist_ok=True)
        self.store=LocalArtifactStore(self.meta/'artifacts')
        self.kernel=Kernel(self.root)
        # Interpreter choices are trusted machine settings, never read from a shared project.
        self.python_setting = Path.home()/'.graphimo'/'interpreters'/self.viewport_id
        if self.python_setting.is_file():
            self.kernel.python = self.python_setting.read_text().strip() or self.kernel.python
        try:
            disabled = self.read_json('disabled-addons.json', [])
            if not isinstance(disabled, list) or not all(isinstance(x, str) for x in disabled):
                raise ValueError('Invalid addon preferences')
            self.disabled_addons = frozenset(disabled)
        except (OSError, ValueError):
            self.disabled_addons = frozenset()
        self.kernel.disabled_addons = self.disabled_addons
        self.lock=threading.RLock()
        # Shared imported modules can belong to several entrypoints in one directory.
        # Always acquire the in-process lock first, including on nested API calls.
        self.writer = FileLock(self.meta.parent / "write.lock")
        with self.writer:
            self.recover_checkout()
        self.busy=False
        self.cancelled=False
        self._interrupt_count=0
        self.queued=[]
        self.phase=''
        self.observers = {}
        self.observer_keys = {}
        self.module_hashes = {}
        self.active_run = None
        self.worker=None
        self.variants = None
        self.loaded_hash=None
        self.snapshot_limit=snapshot_limit
        self.model=self.parse(self.path.read_text())
        self.disk_hash=self.hash(self.model.source)
        self.widgets=Widgets()
        self.kernel.unsolicited=self.unsolicited
        self.state={}
        self.history=self.read_json('history.json', {})
        self.load_steps()
        self.layout=self.read_json('layout.json', {})
        self.controls=self.read_json('controls.json', {})
        self.log_images = {}
        self.logs=self.read_json('agents.json', [])
        self.notice=''
        self.revision=0
        self.load_edits()
        for i in self.model.instances:
            self.state[i]={'status': 'stale' if self.history.get(i) else 'idle', 'ports': [], 'outputs': []}
    @staticmethod
    def hash(s):
        return hashlib.sha256(s.encode()).hexdigest()
    def read_json(self, name, default):
        try:
            return json.loads((self.meta/name).read_text())
        except FileNotFoundError:
            return default
    def persist(self, name, data):
        atomic_text(self.meta/name, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
    def parse(self, source):
        from .groups import local_imports
        return ProjectSource(source, local_imports(source, self.root))
    def imported_module_source(self, ident, scope=None):
        """Read an imported instance's full module without changing its source."""
        if scope:
            from .scopes import ScopeManager
            _, group = ScopeManager(self).get(scope)
            model = group.model
        else:
            model = self.model
        instance = model.instances.get(ident)
        definition = model.definitions.get(instance.function) if instance else None
        if not definition or not definition.imported or not definition.source_path:
            raise GraphError('This block does not come from an imported Python module')
        from .groups import shared_module
        path = self.root / definition.source_path
        if not shared_module(self.root, path):
            path = path.resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise GraphError('The imported module source is unavailable')
        return {
            'source': path.read_text(encoding='utf-8'),
            'source_path': str(path.relative_to(self.root)),
            'entry': definition.entry or definition.name,
        }
    def unsolicited(self, event):
        with self.lock:
            self.widgets.event(event['kind'], event['content'], buffers=event.get('buffers', ()))
    def refresh_modules(self, paths=()):
        """Evict edited modules and groups that captured them via from-imports."""
        files = set(paths) | self.graph_snapshot()['files'].keys()
        self.kernel.changed_modules.update('.'.join(Path(p).with_suffix('').parts) for p in files)
        self.loaded_hash = None
        self.widgets.clear()
        self.invalidate(self.state)

    def clear_kernel(self):
        self.kernel.close()
        self.widgets.clear()
        self.loaded_hash=None
    def reconcile_kernel(self):
        """A lost process invalidates every live result, never disk snapshots."""
        if self.loaded_hash is not None and (not self.kernel.client or not self.kernel.manager.is_alive()):
            self.clear_kernel()
            self.invalidate(self.state)

    def widget_action(self, ident, value=None, click=False, custom=None, buffer_paths=None, buffers=None):
        with self.lock:
            self.check_idle()
            self.check_disk()
            if ident not in self.widgets.models:
                raise GraphError('Widget session expired; rerun its node')
            owner=self.widgets.owners.get(ident)
            if not owner or self.state.get(owner, {}).get('status') != 'valid':
                raise GraphError('Widget output is stale; rerun its node')
            if ident not in self.widgets.visible_ids([v.get('outputs', []) for v in self.state.values() if v.get('status') == 'valid']):
                raise GraphError('Widget is no longer displayed; rerun its node')
            self.busy=True
        buffer=OutputBuffer()
        buffer.items=copy.deepcopy(self.state[owner].get('outputs', []))
        def event(e):
            with self.lock:
                kind, c=e['kind'], e['content']
                if self.widgets.event(kind, c, owner, e.get('buffers', ())):
                    return
                if kind == 'stream':
                    self.log(owner, c.get('text', ''))
                buffer.event(kind, c)
                self.state[owner]['outputs']=copy.deepcopy(buffer.items)
        try:
            raw=decode_buffers(buffers or [])
            paths=buffer_paths or []
            model=self.widgets.models[ident]
            is_custom=bool(model.get('_esm'))
            merged = None
            if custom is not None:
                if not is_custom or paths:
                    raise GraphError('Unsupported custom widget message')
                data={'method': 'custom', 'content': custom}
            elif click:
                data={'method': 'custom', 'content': {'event': 'click'}}
            else:
                if not isinstance(value, dict):
                    raise GraphError('Invalid widget state')
                allowed=set(model)-{'_esm', '_css', '_model_name', '_model_module', '_model_module_version', '_view_name', '_view_module', '_view_module_version'} if is_custom else {'value', 'index', 'indices'}
                keys=set(value)|{path[0] for path in paths if isinstance(path, list) and path}
                if keys-allowed or any(str(k).startswith('_graphimo_') for k in keys):
                    raise GraphError('Unsupported widget update')
                merged=with_buffers(clean_json(value), paths, encode_buffers(raw))
                data={'method': 'update', 'state': value, 'buffer_paths': paths}
            if len(json.dumps(data)) > MAX_WIDGET_BYTES:
                raise GraphError('Widget message too large')
            if merged is not None:
                self.widgets.models[ident].update(merged)
            self.kernel.widget_message(ident, data, event, raw)
            with self.lock:
                self.invalidate(self.model.descendants({owner})-{owner})
        finally:
            with self.lock:
                self.reconcile_kernel()
                self.busy=False
    def node_controls(self, node_id):
        """The controls this block displayed on its last run, by name."""
        found={}
        for item in self.state.get(node_id, {}).get('outputs', []) or []:
            bundle=item.get('application/vnd.graphimo.control+json')
            if isinstance(bundle, dict) and bundle.get('name'):
                found[bundle['name']]=bundle
        return found
    def input_controls(self, ident, parents=None):
        if parents is None:
            parents = self.model.deps()[ident]
        return {name: bundle['value'] for parent in parents
                for name, bundle in self.node_controls(parent).items()}

    def sync_control(self, node_id, name, number):
        for item in self.state[node_id].get('outputs', []) or []:
            shown = item.get('application/vnd.graphimo.control+json')
            if isinstance(shown, dict) and shown.get('name') == name:
                shown['value'] = number
                item['text/plain'] = f"{shown.get('label', name)} = {number}"

    def set_control(self, node_id, name, value):
        """Move a control: the value lives in the kernel, the block does not rerun."""
        with self.lock, self.writer:
            self.check_idle()
            self.check_disk()
            if node_id not in self.model.instances:
                raise GraphError('Unknown node')
            bundle=self.node_controls(node_id).get(str(name))
            if bundle is None:
                raise GraphError(f'This block has no control named {name}')
            try:
                number=float(value)
            except (TypeError, ValueError):
                raise GraphError('A slider value must be a number') from None
            if not math.isfinite(number):
                raise GraphError('A slider value must be a finite number')
            number=min(float(bundle['max']), max(float(bundle['min']), number))
            before = self.graph_snapshot()
            before['branch'] = self.branch_state({})
            self.sync_control(node_id, str(name), number)
            self.controls[str(name)]=number
            self.persist('controls.json', self.controls)
            if before['branch']['controls'] != self.controls:
                # The preset and its initial tuning are one undoable canvas operation.
                if self.edit_undo and node_id in self.edit_undo[-1].get('preset_instances', ()):
                    self.edit_redo.clear()
                    self.save_edits()
                else:
                    self.record_edit(before)
            downstream = self.model.descendants({node_id}) - {node_id}
            self.invalidate(downstream)
        self.push_controls()
        self.log(node_id, f"Control {name} = {number}", kind='control')
        if downstream:
            self.run(node_id, control_changed=True)
        return {'name': str(name), 'value': number}
    def push_controls(self):
        """Give the kernel the values saved beside the notebook."""
        if not self.kernel.client:
            return
        payload=json.dumps(self.controls)
        code=(
            'import graphimo_core.controls as __gc\n'
            f'__gc._VALUES.clear(); __gc._VALUES.update({payload})\n'
        )
        try:
            self.kernel.execute_batch([('__controls__', code, lambda e: None)])
        except Exception:
            pass
    def check_idle(self):
        if self.busy:
            raise GraphError('Wait for the current execution or interrupt it.')
    def check_disk(self):
        if (self.hash(self.path.read_text()) != self.disk_hash
                or self.read_json('layout.json', {}) != self.layout
                or self.loaded_journal != self.journal_version()):
            raise GraphError('File changed outside Graphimo. Reload from disk first.')
    def invalidate(self, ids):
        for i in ids:
            if i in self.state:
                self.state[i]['status']='stale'
    def commit(self, new, save=True):
        old=self.model
        # New source is parsed before any write, and source remains canonical.
        ids={i for i, n in new.instances.items() if old.instances.get(i) != n}
        if new.preamble != old.preamble or new.definitions != old.definitions:
            ids=set(new.instances)
            self.loaded_hash=None
        if save:
            atomic_text(self.path, new.source)
        self.model=new
        self.disk_hash=self.hash(new.source)
        self.revision += 1
        self.state={i: self.state.get(i, {'status': 'idle', 'ports': [], 'outputs': []}) for i in new.instances}
        self.invalidate(new.descendants(ids))
        self.notice=''
    def copy_imported_instance(self, model, ident):
        """Create a project-local editable sibling module for one imported block."""
        instance=model.instances.get(ident)
        definition=model.definitions.get(instance.function) if instance else None
        if not definition or not definition.imported or definition.kind not in {'node', 'group'}:
            raise GraphError('Only an imported Python block or Group can be copied for editing')
        if not definition.source_path or not definition.entry:
            raise GraphError('The imported block source path is unavailable')
        from .groups import shared_module
        original_path = self.root / definition.source_path
        if not shared_module(self.root, original_path):
            original_path = original_path.resolve()
        if not original_path.is_relative_to(self.root) or not original_path.is_file():
            raise GraphError('The imported block source is outside this project')
        alias=f'{definition.entry}_copy_{ident[:6]}'
        suffix=2
        while alias in model.definitions:
            alias=f'{definition.entry}_copy_{ident[:6]}_{suffix}'
            suffix+=1
        clone_path=original_path.with_name(f'{original_path.stem}_graphimo_copy_{ident}_{uuid.uuid4().hex[:8]}.py')
        if clone_path.exists():
            raise GraphError('An editable copy already exists for this block')
        clone_source=original_path.read_text()
        try:
            tree=ast.parse(clone_source)
        except SyntaxError as exc:
            raise GraphError(f'Cannot copy invalid Python source: {exc}') from exc
        if not any(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == definition.entry for item in tree.body):
            raise GraphError('The imported module no longer contains the expected function')
        lines=clone_source.splitlines(keepends=True)
        marker_at=0
        if lines and lines[0].startswith('#!'):
            marker_at=1
        if marker_at < len(lines) and re.match(r'^\s*#.*coding[:=]\s*[-\w.]+', lines[marker_at]):
            marker_at+=1
        for statement in tree.body:
            is_docstring=(statement is tree.body[0] and isinstance(statement, ast.Expr)
                and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str))
            is_future=(isinstance(statement, ast.ImportFrom) and statement.module == '__future__')
            if is_docstring or is_future:
                marker_at=max(marker_at, statement.end_lineno)
        lines.insert(marker_at, '# graphimo:editable-copy\n')
        clone_source=''.join(lines)
        module='.'.join(clone_path.relative_to(self.root).with_suffix('').parts)
        lines=model.source.splitlines(keepends=True)
        lines.insert(model.guard.lineno-1, f'# graphimo:node\nfrom {module} import {definition.entry} as {alias}\n\n')
        atomic_text(clone_path, clone_source)
        try:
            updated=self.parse(''.join(lines))
            updated.instances[ident].function=alias
            updated=self.parse(updated.render())
        except Exception:
            clone_path.unlink(missing_ok=True)
            raise
        return updated, alias, str(clone_path.relative_to(self.root))

    def save_imported_copy(self, model, ident, source):
        instance=model.instances.get(ident)
        definition=model.definitions.get(instance.function) if instance else None
        if not definition or not definition.imported or not definition.editable_copy:
            raise GraphError('This imported block does not have an editable local copy yet')
        if not definition.source_path or not definition.entry:
            raise GraphError('Editable copy source path is unavailable')
        path=(self.root/definition.source_path).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise GraphError('Editable copy source is outside this project')
        previous=path.read_text()
        updated=replace_module_function(previous, definition.entry, source)
        try:
            compile(updated, str(path), 'exec')
            atomic_text(path, updated)
            self.parse(self.model.source)
        except Exception:
            atomic_text(path, previous)
            raise
        return path
    def check_edit_revision(self, op, data):
        if op in ('source', 'undo', 'redo', 'delete_many') and data.get('revision', self.revision) != self.revision:
            raise GraphError('Canvas changed. Review the latest version before retrying.')

    def edit(self, op, data):
        with self.lock, self.writer:
            self.check_idle()
            self.check_disk()
            self.check_edit_revision(op, data)
            if op in ('undo', 'redo'):
                return self.move_edit_history(op)
            before=self.graph_snapshot()
            m=self.parse(self.model.source)
            if op == 'source':
                m=self.parse(data['source'])
                m=self.parse(m.render())
                self.commit(m)
                if data.get('auto_layout'):
                    self.auto_layout(record_history=False)
                self.record_edit(before)
                return {}
            if op == 'upsert_node':
                return self._upsert_node(m, before, data)
            if op == 'function':
                m.check_function_version(data)
                name=data.get('name')
                definition=m.definitions.get(name)
                if definition and definition.imported:
                    ident=data.get('instance_id')
                    instance=m.instances.get(ident)
                    if not instance or instance.function != name:
                        raise GraphError('The selected block no longer matches this imported function')
                    if not definition.editable_copy:
                        raise GraphError('Create a project-local copy before editing this imported block')
                    self.save_imported_copy(m, ident, data.get('source'))
                else:
                    m=m.replace_function(name, data.get('source'))
                try:
                    self.commit(self.parse(m.render()))
                except Exception:
                    if definition and definition.imported:
                        self.restore_graph_snapshot(before)
                    raise
                if definition and definition.imported:
                    self.refresh_modules()
                self.record_edit(before)
                return {'name': name}
            if op == 'fork':
                updated, name, source_path=self.copy_imported_instance(m, data.get('id'))
                try:
                    self.commit(self.parse(updated.render()))
                except Exception:
                    (self.root/source_path).unlink(missing_ok=True)
                    raise
                self.refresh_modules()
                self.record_edit(before)
                return {'id': data['id'], 'function': name, 'source_path': source_path}
            if op == 'add':
                role = block_role(data.get('role'))
                x, y = position(data.get('x', 80), data.get('y', 80))
            if op == 'duplicate':
                coords = {i:position(pos['x'], pos['y']) for i,pos in data.get('layout', {}).items()}
            result = m.edit(op, data)
            self.commit(self.parse(m.render()))
            if op == 'add':
                self.set_layout(result['id'], x, y, role=role, record_history=False)
            elif op == 'duplicate':
                for old, new in result['copies'].items():
                    if old in coords:
                        x, y = coords[old]
                        self.layout[new] = {**self.layout.get(old, {}), 'x':x, 'y':y}
                self.persist('layout.json', self.layout)
            elif op in ('delete', 'delete_many'):
                for ident in (data['ids'] if op == 'delete_many' else [data['id']]):
                    self.layout.pop(ident, None)
                self.persist('layout.json', self.layout)
            self.record_edit(before)
            return result
    def reload(self):
        with self.lock, self.writer:
            self.check_idle()
            self.commit(self.parse(self.path.read_text()), save=False)
            self.layout = self.read_json('layout.json', {})
            self.history = self.read_json('history.json', {})
            self.load_steps()
            self.controls = self.read_json('controls.json', {})
            self.load_edits()
            self.loaded_hash=None
            self.invalidate(self.state)
            # Imported local group modules may be cached; reset rather than silently running old code.
            self.clear_kernel()
    def move_blocks(self, data, scope=None):
        """One drag is one layout write and one undo step, including in groups."""
        with self.lock, self.writer:
            self.check_disk()
            if data.get("revision") != self.revision:
                raise GraphError("Canvas changed. Review positions before moving blocks.")
            before = self.graph_snapshot()
            if scope:
                from .scopes import ScopeManager
                from .groups import GROUP_IN, GROUP_OUT
                _, group = ScopeManager(self).get(scope)
                allowed = set(group.model.instances) | {GROUP_IN, GROUP_OUT}
                layouts = self.read_json("group_layout.json", {})
                positions = layouts.setdefault(scope, {})
            else:
                allowed = self.model.instances
                layouts = positions = self.layout.copy()
            for ident, point in data["positions"].items():
                if ident not in allowed:
                    raise GraphError("Unknown instance")
                x, y = position(point["x"], point["y"])
                positions[ident] = {**positions.get(ident, {}), "x": x, "y": y}
                if point.get("role") is not None:
                    positions[ident]["role"] = block_role(point["role"])
            self.persist("group_layout.json" if scope else "layout.json", layouts)
            if not scope:
                self.layout = layouts
            self.record_edit(before)
            return {"ok": True}

    def set_layout(self, ident, x, y, *, width=None, height=None, role=None, record_history=True):
        x, y = position(x, y)
        with self.lock, self.writer:
            if ident not in self.model.instances:
                raise GraphError('Unknown instance')
            if record_history:
                self.check_disk()
            before=self.graph_snapshot() if record_history else None
            previous=self.layout.get(ident, {})
            item={'x': x, 'y': y}
            if role is not None or 'role' in previous:
                item['role'] = block_role(role) if role is not None else previous['role']
            if width is not None:
                item['width']=dimension(width, 'width', 260, 1600)
            elif 'width' in previous:
                item['width']=previous['width']
            if height is not None:
                item['height']=dimension(height, 'height', 150, 1600)
            elif 'height' in previous:
                item['height']=previous['height']
            self.layout[ident]=item
            self.persist('layout.json', self.layout)
            if record_history:
                self.record_edit(before)

    def _upsert_node(self, m, before, data):
        """Insert or update a single # graphimo:node function without disturbing the rest of main.py."""
        import ast
        raw = (data.get('source') or '').rstrip()
        if not raw:
            raise GraphError('Function source must be non-empty text')
        tree = ast.parse(raw)
        if len(tree.body) != 1 or not isinstance(tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
            raise GraphError('Block code must contain exactly one function')
        fn_name = data.get('name') or tree.body[0].name
        if not raw.lstrip().startswith('# graphimo:node') and not tree.body[0].decorator_list:
            marked_source = f'# graphimo:node\n{raw}\n'
        else:
            marked_source = f'{raw}\n'
        if fn_name in m.definitions:
            if data.get('create_only'):
                raise GraphError('Function already exists. Reuse it or explicitly update its source.')
            definition = m.definitions[fn_name]
            if definition.imported:
                raise GraphError('This function is imported; edit its source module instead')
            m = m.replace_function(fn_name, marked_source)
            self.commit(self.parse(m.render()))
            self.record_edit(before)
            return {'name': fn_name, 'created': False}
        lines = m.source.splitlines(keepends=True)
        lines.insert(m.guard.lineno - 1, f'{marked_source}\n')
        m = self.parse(''.join(lines))
        ident = None
        if data.get('add_instance', True):
            role = block_role(data.get('role'))
            x, y = position(data.get('x', 80), data.get('y', 80))
            ident = m.add(fn_name)
        self.commit(self.parse(m.render()))
        if ident is not None:
            self.set_layout(ident, x, y, role=role, record_history=False)
        self.record_edit(before)
        return {'name': fn_name, 'created': True, **({'id': ident} if ident is not None else {})}

    def auto_layout(self, *, x0=80, y0=80, dx=320, dy=190, record_history=True):
        """Arrange root instances left-to-right by topological DAG depth."""
        with self.lock, self.writer:
            if record_history:
                self.check_disk()
            before = self.graph_snapshot() if record_history else None
            deps = self.model.deps()
            order = self.model.order(deps)
            layers = {}
            rows = {}
            positions = {}
            for ident in order:
                layer = max((layers[d] for d in deps.get(ident, ()) if d in layers), default=-1) + 1
                layers[ident] = layer
                row = rows.get(layer, 0)
                rows[layer] = row + 1
                x, y = position(x0 + layer * dx, y0 + row * dy)
                prev = self.layout.get(ident, {})
                self.layout[ident] = {**prev, 'x': x, 'y': y}
                positions[ident] = {'x': x, 'y': y}
            self.persist('layout.json', self.layout)
            if record_history:
                self.record_edit(before)
            return {'positions': positions}
    def load_steps(self):
        with self.writer:
            self.steps = self.read_json('steps.json', {})
            self.run_steps = {}
            self.step_tail = {}
            for ident, rows in self.steps.items():
                for index, record in enumerate(rows):
                    self.index_step(ident, rows, index)
            self.step_offset = 0
            journal = self.meta / 'steps.jsonl'
            if journal.exists():
                with journal.open('rb') as stream:
                    self.read_steps(stream)

    def index_step(self, ident, rows, index):
        record = rows[index]
        run_id = record['run_id']
        if not index or rows[index - 1]['run_id'] != run_id:
            self.step_tail[ident] = index
        self.run_steps.setdefault(run_id, []).append((ident, record))

    def read_steps(self, stream):
        stream.seek(self.step_offset)
        for line in stream:
            if not line.endswith(b'\n'):
                break  # interrupted write, replace only this tail on the next append
            ident, record = json.loads(line)
            rows = self.steps.setdefault(ident, [])
            rows.append(record)
            self.index_step(ident, rows, len(rows) - 1)
            self.step_offset += len(line)

    def record_step(self, ident, run_id, ctx, content):
        metadata = content.get('metadata') or {}
        marker = metadata.get('graphimo')
        if not isinstance(marker, dict) or type(marker.get('step')) is not int:
            return
        # Freeze the marked display alone, even when display_id is updated later.
        buffer = OutputBuffer()
        buffer.event('display_data', content)
        raw = json.dumps(buffer.items, allow_nan=False).encode()
        if len(raw) > 4 * 1024 * 1024 or buffer.items[0].get('_truncated'):
            raise GraphError('Step exceeds preview size limit')
        ref = self.store.put_bytes(raw, kind='run-output')
        now = time.time()
        record = dict(id=uuid.uuid4().hex, run_id=run_id, step=marker['step'],
                      at=now, seconds=now-ctx['started'], restorable=False,
                      output_artifact=ref.artifact_id, artifact=None, ports=[])
        values = buffer.items[0].get('application/json')
        if 'file' in marker and isinstance(values, dict):
            key, name = marker['file'], values.get('attachment')
            if not re.fullmatch('[a-f0-9]{32}', str(key)) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}', str(name)):
                raise GraphError('Invalid attachment name')
            path = ctx['filename'].parent/key
            attachment = self.store.put_file(path, kind='step-file')
            record['attachment'] = dict(id=attachment.artifact_id, name=name, bytes=attachment.manifest['size'])
            path.unlink()
        if isinstance(values, dict):
            # The serialized step already has a byte budget. Preserve full metric paths.
            record['metrics'] = {key: v for key, v in values.items()
                                 if isinstance(key, str) and type(v) in (int, float)}
        try:
            usage = self.kernel.resources()
            if usage:
                record.setdefault('metrics', {}).update({'kernel.'+k:v for k,v in usage.items()
                    if type(v) in (float,int) and math.isfinite(v)})
        except Exception:
            pass
        line = (json.dumps([ident, record], allow_nan=False) + '\n').encode()
        with self.writer, (self.meta / 'steps.jsonl').open('a+b') as stream:
            self.read_steps(stream)
            stream.truncate(self.step_offset)
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())
            self.step_offset += len(line)
            rows = self.steps.setdefault(ident, [])
            rows.append(record)
            self.index_step(ident, rows, len(rows) - 1)

    def progress(self, ident, run_id, offset=None):
        """Tail the existing append-only step list without sorting or copying its past."""
        with self.lock:
            rows = self.steps.get(ident, [])
            if offset is None:
                offset = len(rows)
                if rows and rows[-1]['run_id'] == run_id:
                    offset = self.step_tail[ident]
                if offset == len(rows) and run_id != self.active_run:
                    offset = next((i for i, r in enumerate(rows) if r['run_id'] == run_id), offset)
            if type(offset) is not int or not 0 <= offset <= len(rows):
                raise GraphError('Invalid step cursor')
            end = min(offset + 64, len(rows))
            return dict(offset=end, more=end < len(rows), running=self.active_run == run_id,
                        items=[{'id': r['id'], 'step': r['step'], 'metrics': r.get('metrics', {})}
                               for r in rows[offset:end] if r['run_id'] == run_id])

    def snapshot_history(self, ident, before=None, run_id=None, limit=20):
        with self.lock:
            records = self.history.get(ident, [])
            steps = self.steps.get(ident, [])
            if before or run_id:
                rows = sorted(records + steps, key=lambda r: r.get('at', 0))
                if before:
                    index = next((i for i, row in enumerate(rows) if row['id'] == before), None)
                    if index is None:
                        raise GraphError('Unknown history cursor')
                    rows = rows[:index]
                if run_id:
                    rows = [r for r in rows if r.get('run_id') == run_id]
                count = len(rows)
            else:
                count = len(records) + len(steps)
                rows = sorted(records[-limit:] + steps[-limit:], key=lambda r: r.get('at', 0))
            items = []
            for record in rows[-limit:]:
                summary = {k:v for k,v in record.items() if k not in ('artifact','output_artifact')}
                summary['ports'] = [{k:v for k,v in port.items() if k != 'architecture'}
                                    for port in record.get('ports', [])]
                items.append(summary)
            return {'items': items, 'before': items[0]['id'] if count > limit else None}

    def identify_addons(self, definitions):
        for definition in definitions:
            scope = definition.get('scope')
            if definition['kind'] != 'meta' or not scope or not re.fullmatch('[a-f0-9]{12}', scope):
                continue
            path = self.meta / 'metablocks' / f'{scope}.json'
            try:
                stamp = path.stat()
                dialect = _addon_id(path, stamp.st_mtime_ns, stamp.st_ino)
            except (OSError, ValueError):
                continue  # Keep the canvas readable even if a sidecar is missing or damaged.
            if dialect:
                definition['dialect'] = dialect

    def _visible_runtime(self, i, blocked, *, compact=False):
        s = self.state[i].copy() if compact else copy.deepcopy(self.state[i])
        records = self.history.get(i)
        if records and s['status'] in ('idle', 'stale') and not (s.get('ports') or s.get('outputs')):
            record = records[-1]
            s.update(status='stale', historical=True, saved_preview=record['id'])
            if not compact and record.get('signature') == self.signature(i):
                s['ports'] = [{k:v for k,v in port.items() if k != 'architecture'}
                              for port in record.get('ports', [])]
        # An explicit historical selection is usable by the kernel but
        # does not certify the current Python source or upstream versions.
        if s.get('historical') and s['status'] == 'valid':
            s['status'] = 'stale'
        if i in blocked:
            s['status']='disabled' if self.model.instances[i].disabled else 'blocked'
            s['reason']=blocked[i]
        return s

    def brief(self, query='', *, source=False):
        """One signature per function, no outputs, widgets, logs or history payloads."""
        with self.lock:
            if not self.busy:
                self.reconcile_kernel()
            edges = self.model.edges()
            blocked = self.model.blocked(edges)
            functions, blocks = {}, {}
            match = query.casefold()
            names = {name for name in self.model.definitions if match in name.casefold()}
            for i, n in self.model.instances.items():
                if n.function not in names and i != query:
                    continue
                runtime = self._visible_runtime(i, blocked, compact=True)
                row = dict(function=n.function, status=runtime['status'])
                if runtime.get('historical'):
                    row['historical'] = True
                if runtime.get('reason'):
                    row['reason'] = str(runtime['reason'])[:240]
                if n.bindings:
                    row['bindings'] = {key: value if source or len(value) <= 120 else value[:119] + '…'
                                       for key, value in n.bindings.items()}
                if self.layout.get(i, {}).get('role'):
                    row['role'] = self.layout[i]['role']
                blocks[i] = row
            names.update(row['function'] for row in blocks.values())
            for name in sorted(names):
                d = self.model.definitions[name]
                info = dict(inputs=[p.name for p in d.inputs], outputs=[p.name[:64] for p in d.outputs])
                required = [p.name for p in d.inputs if p.default is None]
                if required:
                    info['required'] = required
                if d.kind != 'node':
                    info['kind'] = d.kind
                if d.scope:
                    info['scope'] = d.scope
                if source:
                    info['source'] = d.source
                functions[name] = info
            for edge in edges:
                if edge['target'] in blocks:
                    blocks[edge['target']]['bindings'][edge['input']] = [edge['source'], edge['output']]
            return dict(name=self.path.name, revision=self.revision, busy=self.busy,
                        functions=functions, blocks=blocks)

    def view(self):
        with self.lock:
            if not self.busy:
                self.reconcile_kernel()
                self.kernel.drain(self.unsolicited)
            edges = self.model.edges()
            blocked = self.model.blocked(edges)
            definitions = {name:asdict(d) for name,d in self.model.definitions.items()}
            self.identify_addons(definitions.values())
            instances=[]
            for i, n in self.model.instances.items():
                s = self._visible_runtime(i, blocked)
                changed=iteration.diff(self.history.get(i, []))
                changed['caption']=iteration.caption(changed)
                changed['tooltip']=iteration.tooltip(changed)
                latest = self.history.get(i, [])
                changed['run_id'] = latest[-1].get('run_id') if latest else None
                s['iteration']=changed
                page = self.snapshot_history(i)
                instances.append({**vars(n), 'bindings':n.bindings.copy(), 'definition': definitions[n.function], 'runtime': s,
                                  'position': self.layout.get(i), 'history': page['items'], 'history_before': page['before']})
            return {'resources': self.kernel.live_resources() if self.active_run else None, 'name': self.path.name, 'viewport_id': self.viewport_id, 'source': self.model.source, 'definitions': list(definitions.values()), 'instances': instances, 'edges': edges, 'busy': self.busy, 'phase': (f"Variant {self.variants['index']} of {len(self.variants['cases'])}" if self.variants else self.phase), 'queued': list(self.queued), 'notice': self.notice, 'logs': self.logs[-300:], 'revision': self.revision, 'widgets': self.widgets.snapshot(), 'can_undo': bool(self.edit_undo), 'can_redo': bool(self.edit_redo)}
    def log_display(self, ident, run_id, data, metadata):
        # Keep image bytes out of the state polled by every canvas.
        marker = metadata.get('graphimo')
        if isinstance(marker, dict) and type(marker.get('step')) is int:
            values = data.get('application/json')
            metrics = {k: v for k, v in values.items() if type(v) in (float, int)} if isinstance(values, dict) else {}
            self.log(ident, f"Step {marker['step']} · {json.dumps(metrics)}", run_id=run_id, kind='step')
        for mime in ('image/png', 'image/jpeg', 'image/webp'):
            encoded = data.get(mime)
            if not isinstance(encoded, str):
                continue
            self.log(ident, mime, run_id=run_id, kind='image')
            if len(encoded) <= 2 * 1024 * 1024:
                key = uuid.uuid4().hex
                self.log_images[key] = f'data:{mime};base64,{encoded}'
                self.logs[-1]['image'] = key
                while len(self.log_images) > 8:
                    del self.log_images[next(iter(self.log_images))]
            break

    def log(self, ident, text, *, run_id=None, kind='output', actor=None):
        with self.lock:
            self.logs.append({'node': ident, 'text': str(text)[-8000:], 'at': time.time(), 'run_id': run_id, 'kind': kind})
            if actor:
                self.logs[-1]["actor"] = actor
            self.logs=self.logs[-300:]
            if kind == "agent":
                with self.writer:
                    entries = self.read_json("agents.json", [])
                    self.persist("agents.json", entries[-299:] + [self.logs[-1]])
    def check_modules(self):
        # A cached reader must not conceal a missing or edited frozen input.
        if '# frozen experiments ' in self.model.source:
            for name in {node.function for node in self.model.instances.values()}:
                definition = self.model.definitions[name]
                try:
                    list(experiments.frozen_files(self.root, definition.source))
                except (GraphError, OSError):
                    owners = {i for i, n in self.model.instances.items() if n.function == name}
                    self.invalidate(self.model.descendants(owners))
        files = experiments.sources(self)
        hashes = {name: self.hash(text) for name, text in files.items() if name != self.path.name}
        changed = {key for key in hashes.keys() | self.module_hashes.keys()
                   if hashes.get(key) != self.module_hashes.get(key)}
        if changed and self.module_hashes:
            self.kernel.changed_modules.update('.'.join(Path(p).with_suffix('').parts) for p in changed)
            self.loaded_hash = None
            self.model = self.parse(self.model.source)
            owners = {i for i, n in self.model.instances.items()
                      if self.model.definitions[n.function].source_path in changed}
            if any(d.kind == 'group' for d in self.model.definitions.values()):
                self.refresh_modules(changed)
            else:
                self.invalidate(self.model.descendants(owners))
        self.module_hashes = hashes
        return files

    def ensure_loaded(self):
        with self.lock:
            self.reconcile_kernel()
        digest=self.hash(self.model.preamble)
        if self.loaded_hash != digest or not self.kernel.client:
            self.kernel.load(self.model.preamble, self.path)
            self.loaded_hash=digest
            self.push_controls()
    def observer_outputs(self, ident):
        settings = self.observers.get(ident, self.observers.get(self.model.instances[ident].function, {}))
        stamps = {}
        if isinstance(settings, dict):
            for name, options in settings.items():
                try:
                    plugin = self.kernel.resource_plugins.get(name)
                    if plugin is None:
                        raise ValueError('Observer unavailable')
                    hook = getattr(plugin, 'output_key', None)
                    if hook and (value := hook(self.root, **options)) is not None:
                        stamps[name] = self.hash(json.dumps(value, sort_keys=True, allow_nan=False))
                except Exception:
                    stamps[name] = uuid.uuid4().hex
        return stamps

    def refresh_observers(self):
        try:
            self.observers = self.read_json('observers.json', {})
            if not isinstance(self.observers, dict):
                raise ValueError('Expected block names')
            json.dumps(self.observers, allow_nan=False)
        except (OSError, ValueError) as exc:
            self.observers = {}
            self.log('system', f'Observers unavailable: {exc}', kind='stderr')
        keys = {}
        for ident, node in self.model.instances.items():
            settings = self.observers.get(ident, self.observers.get(node.function, {}))
            if not settings or not isinstance(settings, dict):
                continue
            stamps = {}
            for name, options in settings.items():
                try:
                    hook = getattr(self.kernel.resource_plugins.get(name), 'cache_key', None)
                    if hook:
                        stamps[name] = hook(self.root, **options)
                        json.dumps(stamps[name], allow_nan=False)
                except Exception:
                    # An unverifiable dependency is a miss, never a program failure.
                    stamps[name] = uuid.uuid4().hex
            keys[ident] = self.hash(json.dumps([settings, stamps], sort_keys=True))
        changed = {i for i in self.model.instances if keys.get(i) != self.observer_keys.get(i)}
        for ident in keys:
            runtime = self.state[ident]
            if runtime['status'] == 'valid' and runtime.get('observer_outputs', {}) != self.observer_outputs(ident):
                changed.add(ident)
        if changed:
            self.invalidate(self.model.descendants(changed))
        self.observer_keys = keys

    def plan(self, target=None, force=False, cascade=True):
        """The blocks a run will attempt, in execution order, before it starts."""
        m=self.model
        deps=m.deps()
        blocked=m.blocked()
        requested=set()
        if target:
            if target in blocked:
                raise GraphError(blocked[target])
            requested=(m.descendants({target}) if cascade else {target}) - set(blocked)
            selected=requested.copy()
            frontier=list(selected)
            while frontier:
                for p in deps[frontier.pop()]:
                    if p not in selected and (force or self.state[p]['status'] != 'valid'):
                        selected.add(p)
                        frontier.append(p)
        else:
            selected=set(m.instances)
        return [i for i in m.order() if i in selected and i not in blocked
                and (force or i in requested or self.state[i]['status'] != 'valid')]
    def run_variants(self, data):
        with self.lock:
            self.check_idle()
            ident, group = data['id'], data['group']
            if ident not in self.model.instances:
                raise GraphError('Unknown node')
            if not isinstance(group, str) or not group.strip() or len(group) > 4096:
                raise GraphError('Invalid variant group')
            batch = 'cases' in data
            cases = data['cases'] if batch else [data['inputs']]
            node = self.model.instances[ident]
            ports = {p.name for p in self.model.definitions[node.function].inputs}
            if not isinstance(cases, list) or not cases or any(
                    not isinstance(case, dict) or case.keys() - ports for case in cases):
                raise GraphError('Expected a list of input overrides')
            json.dumps(cases, allow_nan=False)
            bindings = node.bindings if batch else data['bindings']
            self.variants = dict(id=ident, group=group, bindings=bindings.copy(), cases=cases,
                                 revision=data['revision'], index=0, batch=batch, fresh=data.get('fresh') is True)
            try:
                return self._next_variant(None)
            except Exception:
                self.variants = None
                raise

    def _next_variant(self, previous):
        # Called under the project lock, including the handoff between runs.
        seq = self.variants
        ident = seq['id']
        with self.writer:
            self.check_disk()
            self.check_edit_revision('source', seq)
            model = self.parse(self.model.source)
            model.instances[ident].bindings = seq['bindings'].copy()
            for port, value in seq['cases'][seq['index']].items():
                if seq['batch'] and isinstance(value, str) and value.startswith('$previous.'):
                    name = value[len('$previous.'):]
                    points = [row for key, row in self.run_steps.get(previous, ())
                              if key == ident and name in row.get('metrics', {})]
                    if not points:
                        raise GraphError('No previous metric for ' + value)
                    value = points[-1]['metrics'][name]
                model.set_binding(ident, port, repr(value))
            model = self.parse(model.render())
            if ident in model.blocked():
                raise GraphError('Variant has missing inputs')
            before = self.graph_snapshot()
            self.commit(model)
            self.record_edit(before)
            if seq['fresh']:
                self.reset()
            seq['index'] += 1
            seq['revision'] = self.revision
            return dict(run_id=self.run(ident, group=seq['group']), revision=self.revision)

    def run(self, target=None, force=False, parallel=False, cascade=True, *, control_changed=False, group=None):
        with self.lock:
            self.check_idle()
            self.check_disk()
            if target and target not in self.model.instances:
                raise GraphError('Unknown node')
            files = self.check_modules()
            self.refresh_observers()
            self.queued=self.plan(target, force, cascade)
            if control_changed and self.state[target]['status'] == 'valid':
                self.queued.remove(target)
            self.phase='starting the Python kernel' if not self.kernel.client else 'running'
            self.busy=True
            self.cancelled=False
            self._interrupt_count=0
            self.notice=''
            run_id=uuid.uuid4().hex
            try:
                self.run_manifest = experiments.begin(self, run_id, target, force, parallel, cascade, files, group=group)
            except Exception as exc:
                self.run_manifest = None
                self.log('system', f'Run metadata unavailable: {exc}', kind='stderr', run_id=run_id)
            self.active_run = run_id
            label=self.model.instances[target].function if target else 'graph'
            self.log('system', f'Run started · {label}', run_id=run_id, kind='run_start')
            self.worker=threading.Thread(target=self._run, args=(target, force, parallel, run_id), daemon=True)
            self.worker.start()
            return run_id
    def _run(self, target, force, parallel, run_id):
        run_error=None
        self.mutated=set()
        self.kernel.start_sampling()
        try:
            try:
                self.ensure_loaded()
            finally:
                with self.lock:
                    self.phase='running'
            m=self.model
            edges = m.edges()
            deps = m.deps(edges)
            children = m.children(edges)
            queued = set(self.queued).difference(m.blocked(edges))
            # The first pending node is ready by topological order. Only
            # parallel waves need to search for other independent nodes.
            todo = dict.fromkeys(i for i in m.order(deps) if i in queued)
            while todo and not self.cancelled:
                ready = []
                for i in todo:
                    if not any(parent in todo for parent in deps[i]):
                        ready.append(i)
                        if not parallel or len(ready) == 4:
                            break
                if not ready:
                    raise GraphError('No runnable node in execution plan')
                jobs = []
                for i in ready:
                    del todo[i]
                    if any(self.state[p]['status'] != 'valid' for p in deps[i]):
                        continue
                    jobs.append(i)
                if jobs:
                    self.execute_nodes(jobs, deps, children, run_id=run_id)
        except Exception as e:
            run_error=str(e)
            with self.lock:
                self.notice=run_error
                self.log('system', run_error, run_id=run_id, kind='run_error')
        finally:
            with self.lock:
                if self.cancelled:
                    outcome = 'interrupted'
                elif run_error or any(self.state[i]['status'] == 'error' for i in self.queued):
                    outcome = 'failed'
                else:
                    outcome = 'completed'
                self.log('system', 'Run ' + outcome, run_id=run_id, kind='run_end')
                # Preserve Python aliasing within this run. Never reuse mutated inputs on the next one.
                if self.mutated:
                    self.invalidate(i for i in self.model.descendants(self.mutated)
                                    if self.state[i]['status'] == 'valid')
                self.busy=False
                samples = self.kernel.finish_sampling()
                if self.run_manifest:
                    if samples:
                        self.run_manifest['resources'] = samples
                    try:
                        experiments.finish(self, self.run_manifest, outcome)
                    except Exception as exc:
                        self.log('system', f'Run metadata unavailable: {exc}', kind='stderr', run_id=run_id)
                self.active_run = None
                self.queued=[]
                self.phase=''
                if self.variants:
                    if outcome == 'completed' and self.variants['index'] < len(self.variants['cases']):
                        try:
                            if experiments.read(self, run_id)['status'] != 'completed':
                                raise GraphError('Previous run was not saved')
                            self._next_variant(run_id)
                        except Exception as exc:
                            self.notice = f'Variants stopped: {exc}'
                            self.log('system', self.notice, kind='run_error', run_id=run_id)
                    if not self.busy:
                        self.variants = None
    def execute_nodes(self, ids, deps, children, *, run_id=None):
        with tempfile.TemporaryDirectory(dir=self.meta) as temp:
            jobs=[]
            records={}
            for i in ids:
                n=self.model.instances[i]
                d=self.model.definitions[n.function]
                filename=Path(temp)/(i+'.pkl')
                context={'ports': [], 'buffer': OutputBuffer(), 'inner': {}, 'group_inputs': [], 'checkpoint': {}, 'started': time.time(), 'filename': filename}
                records[i]=context
                with self.lock:
                    context['previous'] = self.state[i]
                    self.invalidate(self.model.descendants({i}, children=children))
                    self.state[i]={'status': 'running', 'run_id': run_id, 'ports': [], 'outputs': [], 'inner': {}}
                    self.log(i, 'Started', run_id=run_id, kind='node_start')
                def event(e, i=i, ctx=context):
                    kind, c=e['kind'], e['content']
                    with self.lock:
                        if self.widgets.event(kind, c, i, e.get('buffers', ())):
                            return
                        if kind == 'stream':
                            self.log(i, c.get('text', ''), run_id=run_id, kind='stderr' if c.get('name') == 'stderr' else 'stdout')
                        elif kind == 'error':
                            self.log(i, c.get('ename', '')+': '+c.get('evalue', ''), run_id=run_id, kind='stderr')
                        data=c.get('data', {})
                        mutated=data.get('application/vnd.graphimo.mutated+json')
                        if mutated:
                            self.mutated.update(k for k, node in self.model.instances.items() if node.variable in mutated)
                            self.log(i, 'Modified inputs: ' + ', '.join(mutated), run_id=run_id, kind='mutation')
                            return
                        custom=data.get('application/vnd.graphimo.result+json')
                        inner=data.get('application/vnd.graphimo.inner+json')
                        group_inputs=data.get('application/vnd.graphimo.group-inputs+json')
                        if group_inputs:
                            ctx['group_inputs']=group_inputs.get('ports', [])
                        elif custom:
                            ctx['ports']=custom.get('ports', [])
                            ctx['checkpoint']=custom.get('checkpoint', {})
                        elif inner:
                            scope=ctx['inner']
                            for part in inner['path'][: -1]:
                                scope=scope.setdefault(part, {'status': 'running'}).setdefault('inner', {})
                            scope.setdefault(inner['path'][-1], {}).update({k: v for k, v in inner.items() if k != 'path'})
                        else:
                            ctx['buffer'].event(kind, c)
                            if kind in ('display_data', 'update_display_data'):
                                self.log_display(i, run_id, data, c.get('metadata') or {})
                                try:
                                    self.record_step(i, run_id, ctx, c)
                                except Exception as exc:
                                    self.log(i, f'Step not saved: {exc}', run_id=run_id, kind='stderr')
                        self.state[i].update(ports=copy.deepcopy(ctx['ports']), outputs=copy.deepcopy(ctx['buffer'].items), inner=copy.deepcopy(ctx['inner']), group_inputs=copy.deepcopy(ctx['group_inputs']))
                observers = self.observers.get(i, self.observers.get(n.function, {}))
                if not isinstance(observers, dict):
                    observers = {}
                code=f'__g_run(__g_ns, __g_results, {n.variable!r}, {n.function!r}, {n.bindings!r}, {len(d.outputs)}, {str(filename)!r}, {self.snapshot_limit}, {observers!r})'
                jobs.append((i, code, event))
            outcomes=self.kernel.execute_batch(jobs)
            if not self.kernel.client:
                with self.lock:
                    self.clear_kernel()
                    self.invalidate(self.state)
            for i, _, _ in jobs:
                ctx=records[i]
                checkpoint=ctx['checkpoint']
                filename=ctx['filename']
                try:
                    if outcomes.get(i):
                        raise GraphError(outcomes[i])
                    if not self.kernel.client:
                        raise GraphError('Kernel lost')
                    if self.cancelled:
                        raise GraphError('Interrupted')
                    artifact=None
                    if checkpoint.get('saved') and filename.is_file():
                        artifact=self.store.put_file(filename, kind=checkpoint.get('kind', 'python-checkpoint'), metadata={'instance_id': i}).artifact_id
                    output_path=Path(temp)/(i+'.outputs.json')
                    output_path.write_text(json.dumps(ctx['buffer'].items, ensure_ascii=False, allow_nan=False))
                    output_artifact=self.store.put_file(output_path, kind='run-output', metadata={'instance_id': i}).artifact_id
                    record = {
                        'output_artifact': output_artifact,
                        'id': uuid.uuid4().hex,
                        'run_id': run_id,
                        'at': time.time(),
                        'seconds': time.time() - ctx['started'],
                        'artifact': artifact,
                        'restorable': bool(artifact),
                        'reason': checkpoint.get('reason'),
                        'ports': ctx['ports'],
                        'signature': self.signature(i),
                        'observer_outputs': self.observer_outputs(i),
                        'controls': self.input_controls(i, deps[i]),
                        'digest': iteration.digest(ctx['buffer'].items, ctx['ports']),
                        'parents': {p: self.state[p].get('version') for p in deps[i]},
                        'arity': len(self.model.definitions[self.model.instances[i].function].outputs),
                    }
                    with self.lock, self.writer:
                        self.check_disk()
                        history = self.read_json('history.json', {})
                        history.setdefault(i, []).append(record)
                        self.persist('history.json', history)
                        self.history = history
                        self.state[i].update(status='valid', version=record['id'], seconds=record['seconds'],
                                             observer_outputs=record['observer_outputs'])
                        if any(self.state[parent].get('historical') for parent in record['parents']):
                            self.state[i]['historical'] = True
                        self.log(i, f"Completed in {record['seconds']:.2f}s", run_id=run_id, kind='node_end')
                except Exception as e:
                    with self.lock:
                        previous = ctx['previous']
                        if previous.get('version'):
                            self.state[i] = {**previous, 'historical': True}
                        self.state[i].update(status='error', reason=str(e))
                        self.log(i, e, run_id=run_id, kind='node_error')
    def signature(self, i):
        definition = self.model.definitions[self.model.instances[i].function]
        digest = self.module_hashes.get(definition.source_path, '')
        if definition.kind == 'group':
            digest = json.dumps(self.module_hashes, sort_keys=True)
        import sys
        environment = '' if self.kernel.python == sys.executable else self.kernel.python
        return self.hash(environment + self.model.preamble + repr(definition) + repr(self.model.instances[i]) + digest + self.observer_keys.get(i, ""))
    def restore(self, i, version):
        with self.lock:
            self.check_idle()
            self.check_disk()
            self.check_modules()
            self.refresh_observers()
            definition = self.model.definitions[self.model.instances[i].function]
            list(experiments.frozen_files(self.root, definition.source))
            rec=next((h for h in self.history.get(i, []) if h['id'] == version), None)
            if not rec or not rec['artifact']:
                raise GraphError('Snapshot unavailable')
            if rec.get('arity', len(rec.get('ports', []))) != len(self.model.definitions[self.model.instances[i].function].outputs):
                raise GraphError('Snapshot output arity differs from current node')
            if i in self.model.blocked():
                raise GraphError('Node is blocked')
            self.busy=True
        try:
            self.ensure_loaded()
            n=self.model.instances[i]
            with tempfile.TemporaryDirectory(dir=self.meta) as temp:
                p=Path(temp)/'result.pkl'
                self.store.materialize(self.store.get(rec['artifact']), p)
                outputs=[]
                if rec.get('output_artifact'):
                    op=Path(temp)/'outputs.json'
                    self.store.materialize(self.store.get(rec['output_artifact']), op)
                    outputs=json.loads(op.read_text())
                    for o in outputs:
                        if 'application/vnd.jupyter.widget-view+json' in o:
                            o.pop('application/vnd.jupyter.widget-view+json')
                            o['text/plain']='Historical widget — rerun the node to reconnect.'
                self.kernel.execute(f'__g_restore(__g_results, {n.variable!r}, {str(p)!r})')
            with self.lock:
                self.invalidate(self.model.descendants({i}))
                parents_match=all(self.state[p].get('status') == 'valid' and not self.state[p].get('historical') and self.state[p].get('version') == v for p, v in rec.get('parents', {}).items())
                parents_match = parents_match and self.input_controls(i) == rec.get('controls', {})
                # Explicit restore selects historical output even if parent versions differ.
                self.state[i]={'status': 'valid', 'ports': rec['ports'], 'outputs': outputs, 'version': version, 'restored': True, 'historical': not parents_match or rec['signature'] != self.signature(i)}
                self.state[i]['observer_outputs'] = rec.get('observer_outputs', {})
                if self.state[i]['observer_outputs'] != self.observer_outputs(i):
                    self.state[i]['historical'] = True
                for name in self.node_controls(i).keys() & self.controls.keys():
                    self.sync_control(i, name, self.controls[name])
        finally:
            with self.lock:
                self.busy=False
    def snapshot_preview(self, i, version):
        with self.lock:
            records = self.history.get(i, [])
            rec = next((h for h in records if h.get('id') == version), None)
            if not rec:
                rec = next((h for h in reversed(self.steps.get(i, [])) if h['id'] == version), None)
            if not rec or not rec.get('output_artifact'):
                raise GraphError('Snapshot output unavailable')
            ref = self.store.get(rec['output_artifact'])
            if int(ref.manifest.get('size', 0)) > 4 * 1024 * 1024:
                raise GraphError('Snapshot preview exceeds 4 MiB; restore it to inspect the output')
            outputs = json.loads(self.store.read_bytes(ref))
            if not isinstance(outputs, list):
                raise GraphError('Snapshot output is malformed')
            latest = records[-1] if records else rec
            comparison = None
            if rec is not latest and all(
                r.get('digest') and r.get('signature') and isinstance(r.get('parents'), dict)
                for r in (rec, latest)
            ):
                delta = iteration.diff([rec, latest])
                comparison = {key: delta[key] for key in
                              ('same_source', 'same_inputs', 'changed', 'delta_seconds')}
                comparison['latest_run_id'] = latest.get('run_id')
                comparison['latest_id'] = latest['id']
            return {
                'id': rec['id'],
                'run_id': rec.get('run_id'),
                'comparison': comparison,
                'step': rec.get('step'),
                'attachment': rec.get('attachment'),
                'at': rec.get('at'),
                'seconds': rec.get('seconds'),
                'restorable': bool(rec.get('restorable')),
                'ports': copy.deepcopy(rec.get('ports', [])),
                'outputs': outputs,
            }
    def interrupt(self, force=False):
        with self.lock:
            self.cancelled=True
            count = self._interrupt_count
            self._interrupt_count += 1
            should_force = force or (count >= 1 and self.busy)
        if should_force:
            self.kernel.kill()
            with self.lock:
                self.loaded_hash = None
            return {'forced': True}
        self.kernel.interrupt()
        return {'forced': False}
    def reset(self):
        with self.lock:
            self.check_idle()
            self.clear_kernel()
            self.invalidate(self.state)
    def close(self):
        if self.busy:
            self.interrupt()
        if self.worker:
            self.worker.join(timeout=3)
        try:
            self.kernel.close()
        finally:
            self.kernel.close_canvas()
