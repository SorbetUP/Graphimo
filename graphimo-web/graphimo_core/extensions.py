"""Generic addon registry, opaque revisioned sidecars, materialized Python modules."""
from __future__ import annotations
from .addons import discover
import json, re, uuid, copy, os, tempfile
from hashlib import sha256
from pathlib import Path
from .source import GraphError
from .project import atomic_text, position

class Components:
    """Canvas overrides nearest ancestor, then personal components."""
    def __init__(self, meta, libraries=None):
        self.meta = meta
        self.local = meta / ".components"
        libraries = libraries or {}
        self.roots = [self.local, *(v for k, v in libraries.items() if k not in ("Personal", "Canvas"))]
        if "Personal" in libraries:
            self.roots.append(libraries["Personal"])

    @staticmethod
    def files(folder, pattern):
        if folder.is_symlink():
            return []
        return sorted(p for p in folder.glob(pattern) if not p.is_symlink() and p.is_file())

    def functions(self, folder):
        return [p.stem for p in self.files(folder, "*.py") if p.stem.isidentifier()]

    def _folder(self, root, addon):
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", addon):
            raise GraphError("Invalid component provider")
        folder = root / addon
        if root.is_symlink() or folder.is_symlink():
            raise GraphError("Invalid component folder")
        return folder

    @staticmethod
    def publish(path, text):
        """Publish a complete file without replacing a competing writer."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8") as temp:
            temp.write(text)
            temp.flush()
            os.fsync(temp.fileno())
            try:
                os.link(temp.name, path)
            except FileExistsError:
                if path.is_symlink() or path.read_text(encoding="utf-8") != text:
                    raise GraphError("Conflicting saved component " + path.stem)

    def share(self, addon, key, fingerprint, destination):
        entry = self.entries(addon).get(key)
        if entry is None or sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest() != fingerprint:
            raise GraphError("This component changed. Reopen the library.")
        self._write(addon, {key: entry}, destination=destination)

    def _write(self, addon, entries, *, destination=None):
        folder = self._folder(destination or self.local, addon)
        for key, value in entries.items():
            path = folder / (sha256(key.encode()).hexdigest() + ".json")
            if path.is_symlink():
                raise GraphError("Invalid component path")
            text = json.dumps([key, value], ensure_ascii=False, allow_nan=False)
            if destination is not None:
                self.publish(path, text)
            elif not path.exists() or path.read_text(encoding="utf-8") != text:
                atomic_text(path, text)

    def _migrate(self, addon):
        self._folder(self.local, addon)
        old = self.meta / (addon + ".library.json")
        if old.is_file() and not old.is_symlink():
            self._write(addon, json.loads(old.read_text(encoding="utf-8")), destination=self.local)
            old.rename(old.with_name(old.name + "." + uuid.uuid4().hex + ".bak"))

    def update(self, addon, entries):
        self._migrate(addon)
        self._write(addon, entries)

    def entries(self, addon):
        self._migrate(addon)
        result = {}
        for root in self.roots:
            for path in self.files(self._folder(root, addon), "*.json"):
                key, value = json.loads(path.read_text(encoding="utf-8"))
                result.setdefault(key, value)
        return result


class ExtensionManager:
    def __init__(self, project, libraries=None):
        self.components = Components(project.meta, libraries)
        self.project=project
        self.dir=project.meta/'metablocks'
        self.dir.mkdir(exist_ok=True)
        self.plugins, self.errors = discover(project.disabled_addons)
        project.kernel._plugins = self.plugins
        self.history={}
    def catalog(self):
        items = []
        for name, plugin in self.plugins.items():
            try:
                item = dict(id=name, title=getattr(plugin, 'title', name),
                            templates=getattr(plugin, 'templates', []))
                for key in ('palette', 'viewer_url', 'snapshot_url', 'action'):
                    item[key] = getattr(plugin, key, None)
                json.dumps(item, allow_nan=False)
                items.append(item)
            except Exception as exc:
                self.errors[name] = str(exc)
        return items
    def path(self, ident):
        if not re.fullmatch('[a-f0-9]{12}', ident):
            raise GraphError('Invalid MetaBlock ID')
        return self.dir/(ident+'.json')
    def load(self, ident):
        try:
            return json.loads(self.path(ident).read_text())
        except FileNotFoundError:
            raise GraphError('Unknown MetaBlock')
    def save(self, r):
        data=json.dumps(r, allow_nan=False, indent=2)
        if len(data.encode()) > 8*1024*1024:
            raise GraphError('MetaBlock state exceeds 8 MiB')
        atomic_text(self.path(r['id']), data)
    def revision(self, state):
        return self.project.hash(json.dumps(state, sort_keys=True, allow_nan=False))
    def plugin(self, r):
        if r['dialect'] not in self.plugins:
            raise GraphError('Addon unavailable; original state preserved')
        return self.plugins[r['dialect']]
    def module_path(self, r):
        return self.project.root/'graphimo_models'/(r['function']+'.py')
    def materialize(self, r):
        text=self.plugin(r).materialize(r['state'], r['function'])
        compile(text, str(self.module_path(r)), 'exec')
        folder=self.module_path(r).parent
        folder.mkdir(exist_ok=True)
        (folder/'__init__.py').touch(exist_ok=True)
        atomic_text(self.module_path(r), text)
        r['materialized']=self.revision(r['state'])
        self.save(r)
    def create_module(self, dialect, name, options):
        p=self.project
        p.check_idle()
        p.check_disk()
        if dialect not in self.plugins:
            raise GraphError('Unknown addon')
        if not name.isidentifier() or name.startswith('_'):
            raise GraphError('Use a valid Python identifier for the model name')
        ident=uuid.uuid4().hex[: 12]
        fn=f'build_{name}_{ident[:6]}'
        state=self.plugins[dialect].create(ident, name, options)
        r={'id': ident, 'dialect': dialect, 'name': name, 'function': fn, 'state': state, 'materialized': None}
        self.materialize(r)
        return ident, fn

    def create(self, dialect, name, options, parent=None, x=80, y=80):
        p = self.project
        ident, fn = self.create_module(dialect, name, options)
        from .scopes import ScopeManager
        instance = ScopeManager(p).add_definition(
            fn, f"from graphimo_models.{fn} import {fn}", parent, x, y
        )
        return {'id': ident, 'instance': instance}
    def view(self, ident, scope='forward'):
        r=self.load(ident)
        revision=self.revision(r['state'])
        if r['dialect'] not in self.plugins:
            return {'id': ident, 'unavailable': True, 'name': r['name'], 'state': r['state'], 'revision': revision}
        view=self.plugin(r).project(r['state'], scope)
        if hasattr(self.plugin(r), 'validate_source'):
            original = self.module_path(r).read_text()
            view['file_hash'] = self.project.hash(original)
            view['legacy'] = 'source' not in r['state'] and ' -> dict:' in original
            if not view['legacy'] and original != self.plugin(r).materialize(r['state'], r['function']):
                raise GraphError('Module was edited externally. Reconcile it before opening the editor.')
        layouts = self.project.read_json('meta_layout.json', {}).get(ident, {})
        layout = layouts.get(scope, {})
        return {**view, 'id': ident, 'revision': revision, 'materialized': r['materialized'] == revision, 'function': r['function'], 'can_undo': bool(self.history.get(ident, {}).get('undo')), 'can_redo': bool(self.history.get(ident, {}).get('redo')), 'layout': layout}
    def edit(self, ident, action, data):
        p=self.project
        p.check_idle()
        p.check_disk()
        r=self.load(ident)
        plugin=self.plugin(r)
        if data.get('revision') and data['revision'] != self.revision(r['state']):
            raise GraphError('MetaBlock changed; reopen before editing')
        history=self.history.setdefault(ident, {'undo': [], 'redo': []})
        if action == 'save_model' and hasattr(plugin, 'validate_source'):
            if data.get('revision') != self.revision(r['state']):
                raise GraphError('Model has changed. Reopen before editing.')
            source = data.get('source')
            plugin.validate_source(source)
            path = self.module_path(r)
            original = path.read_text()
            if data.get('file_hash') != p.hash(original):
                raise GraphError('Module changed on disk. Reopen before saving.')
            previous = copy.deepcopy(r)
            r['state']['source'] = source
            try:
                self.materialize(r)
                owners = {i for i, node in p.model.instances.items() if node.function == r['function']}
                if owners and not any(d.kind == 'group' for d in p.model.definitions.values()):
                    # Keep unrelated live values and the running Python process.
                    import importlib.util
                    Path(importlib.util.cache_from_source(str(path))).unlink(missing_ok=True)
                    p.kernel.changed_modules.add("graphimo_models." + path.stem)
                    p.loaded_hash = None
                    p.invalidate(p.model.descendants(owners))
                    p.revision += 1
                else:
                    p.reload()
            except Exception:
                atomic_text(path, original)
                self.save(previous)
                raise
            if hasattr(plugin, 'learn'):
                try:
                    learned = {}
                    plugin.learn(source, learned)
                    self.components.update(plugin.id, learned)
                except Exception as exc:
                    self.errors[plugin.id] = f"Component library: {exc}"
            return self.view(ident)
        if action == 'apply' and not hasattr(plugin, 'apply'):
            raise GraphError('This architecture is read-only')
        if action == 'apply':
            next_state=plugin.apply(copy.deepcopy(r['state']), data['intent'])
            history['undo'].append(r['state'])
            history['undo']=history['undo'][-50:]
            history['redo'].clear()
            r['state']=next_state
            self.save(r)
        elif action in ('undo', 'redo'):
            if not history[action]:
                raise GraphError('Nothing to '+action)
            other='redo' if action == 'undo' else 'undo'
            history[other].append(r['state'])
            r['state']=history[action].pop()
            self.save(r)
        elif action == 'materialize':
            self.materialize(r)
            p.reload()
        else:
            raise GraphError('Unknown MetaBlock action')
        return self.view(ident, data.get('scope', 'forward'))

    def layout(self, ident, scope, element, x, y):
        record = self.load(ident)
        x, y = position(x, y)
        values=self.project.read_json('meta_layout.json', {})
        values.setdefault(ident, {}).setdefault(scope, {})[element]={'x': x, 'y': y}
        self.project.persist('meta_layout.json', values)

    def _nested_inspection_target(self, ident, reference):
        """Validate a nested MetaBlock path and return its kernel-only result key."""
        p=self.project
        if not isinstance(reference, dict) or reference.get('kind') != 'nested':
            raise GraphError('Invalid nested runtime reference')
        owner=reference.get('owner')
        groups=reference.get('groups')
        instance=reference.get('instance')
        scope=reference.get('scope')
        if (not isinstance(owner, str) or '/' in owner or not isinstance(groups, list)
                or len(groups) > 30 or any(not isinstance(x, str) or not x or '/' in x for x in groups)
                or not isinstance(instance, str) or not instance or '/' in instance
                or not isinstance(scope, str)):
            raise GraphError('Invalid nested runtime reference')

        root_node=p.model.instances.get(owner)
        root_definition=p.model.definitions.get(root_node.function) if root_node else None
        if not root_definition or root_definition.kind != 'group' or not root_definition.scope:
            raise GraphError('Nested inspection must start at a root Group instance')
        root_state=p.state.get(owner, {})
        if root_state.get('status') != 'valid':
            raise GraphError('Run the containing Group before inspecting its MetaBlock')

        from .scopes import ScopeManager
        scopes=ScopeManager(p)
        current_scope=root_definition.scope
        runtime=root_state.get('inner', {})
        for group_id in groups:
            _, parent_group=scopes.get(current_scope)
            nested_node=parent_group.model.instances.get(group_id)
            nested_definition=parent_group.model.definitions.get(nested_node.function) if nested_node else None
            if not nested_definition or nested_definition.kind != 'group' or not nested_definition.scope:
                raise GraphError('Nested runtime path does not traverse a Group instance')
            runtime_group=runtime.get(group_id, {})
            if runtime_group.get('status') != 'valid':
                raise GraphError('Nested Group runtime is stale; rerun its owner')
            runtime=runtime_group.get('inner', {})
            current_scope=nested_definition.scope

        requested_path, current_group=scopes.get(scope)
        expected_path=(p.root/current_scope).resolve()
        if requested_path != expected_path:
            raise GraphError('Nested runtime scope does not match the Group path')
        meta_node=current_group.model.instances.get(instance)
        meta_definition=current_group.model.definitions.get(meta_node.function) if meta_node else None
        if not meta_definition or meta_definition.kind != 'meta' or meta_definition.scope != ident:
            raise GraphError('Nested instance is not this MetaBlock')
        if runtime.get(instance, {}).get('status') != 'valid':
            raise GraphError('MetaBlock runtime is stale; rerun its containing Group')

        # run_call receives the generated Python variable name as its ident;
        # map the validated root cell ID to that runtime-only owner component.
        path_parts=[root_node.variable, *groups, instance]
        if len(path_parts) > 32 or any(not isinstance(part, str) or not part or '/' in part for part in path_parts):
            raise GraphError('Nested runtime path exceeds the supported limit')
        key='__graphimo_nested__:' + '/'.join(path_parts)
        if len(key) > 512:
            raise GraphError('Nested runtime path exceeds the supported limit')
        return key

    def inspect(self, ident, instance, options):
        p=self.project
        with p.lock:
            p.reconcile_kernel()
            p.check_idle()
            p.check_disk()
            r=self.load(ident)
            plugin=self.plugin(r)
            nested_key=None
            if isinstance(instance, str):
                if instance not in p.model.instances or p.model.definitions[p.model.instances[instance].function].scope != ident:
                    raise GraphError('Select a root instance of this MetaBlock')
                if p.state[instance]['status'] != 'valid':
                    raise GraphError('Run the model block first')
                variable=p.model.instances[instance].variable
            else:
                nested_key=self._nested_inspection_target(ident, instance)
                variable='__graphimo_nested_inspect__:' + uuid.uuid4().hex
            if r.get('materialized') != self.revision(r['state']):
                raise GraphError('MetaBlock source is stale; materialize and rerun it before inspection')
            if not hasattr(plugin, 'inspection_code'):
                raise GraphError('This addon does not provide runtime inspection')
            code=plugin.inspection_code(variable, options, r['state'])
            if nested_key is not None:
                indented='\n'.join('    '+line for line in code.splitlines())
                code=(
                    'from graphimo_core.kernel_support import nested_runtime_object as __g_nested_runtime_object\n'
                    'try:\n'
                    f'    __g_results[{variable!r}] = __g_nested_runtime_object({nested_key!r})\n'
                    f'{indented}\n'
                    'finally:\n'
                    f'    __g_results.pop({variable!r}, None)\n'
                )
            p.busy=True
        try:
            events=p.kernel.execute(code, timeout=120)
            for e in events:
                result=e['content'].get('data', {}).get('application/vnd.graphimo.inspect+json')
                if result is not None:
                    return result
            raise GraphError('Addon returned no inspection result')
        finally:
            with p.lock:
                p.busy=False
