"""Project-local undo history. Python and the current layout always win on reopen."""
from contextlib import contextmanager
import copy
import json

from .source import GraphError


class EditHistory:
    edit_history_limit = 100

    def journal_version(self):
        # Atomic replacement changes the inode even for edits confined to groups.
        try:
            stat = (self.meta / "edits.json").stat()
        except FileNotFoundError:
            return None
        return stat.st_ino, stat.st_mtime_ns, stat.st_size

    def load_edits(self):
        self.loaded_journal = self.journal_version()
        self.edit_undo, self.edit_redo = [], []
        try:
            journal = self.read_json("edits.json", {})
        except json.JSONDecodeError:
            return
        if journal and journal.get("head") == self.edit_digest():
            self.edit_undo = journal["undo"]
            self.edit_redo = journal["redo"]

    def edit_digest(self):
        return self.hash(json.dumps(self.graph_snapshot(), sort_keys=True))

    def save_edits(self):
        self.revision += 1
        self.persist("edits.json", dict(head=self.edit_digest(),
                                        undo=self.edit_undo, redo=self.edit_redo))
        self.loaded_journal = self.journal_version()

    def graph_snapshot(self):
        files={}
        from .groups import GroupSource
        pending=[self.model]
        visited=set()
        while pending:
            model=pending.pop()
            for definition in model.definitions.values():
                if not definition.source_path:
                    continue
                path=(self.root/definition.source_path).resolve()
                if not path.is_relative_to(self.root) or not path.is_file():
                    continue
                relative=str(path.relative_to(self.root))
                if definition.editable_copy:
                    files[relative]=path.read_text()
                elif definition.kind == 'group' and relative not in visited:
                    visited.add(relative)
                    source=path.read_text()
                    files[relative]=source
                    pending.append(GroupSource(source, self.root).model)
        return {'groups': self.read_json('group_layout.json', {}), 'source': self.model.source, 'layout': copy.deepcopy(self.layout), 'files': files}
    def record_edit(self, before):
        if before == self.graph_snapshot():
            return
        self.edit_undo.append(before)
        del self.edit_undo[:-self.edit_history_limit]
        self.edit_redo.clear()
        self.save_edits()
    def restore_graph_snapshot(self, snapshot):
        from .project import atomic_text
        current_files=self.graph_snapshot().get('files', {})
        target_files=snapshot.get('files', {})
        files_changed=current_files != target_files
        for relative in target_files:
            path = (self.root / relative).resolve()
            if not path.is_relative_to(self.root) or path.suffix != '.py':
                raise GraphError('Invalid history path')
            if relative not in current_files and path.exists() and path.read_text() != target_files[relative]:
                raise GraphError('History would overwrite an existing file')
        for relative in current_files.keys()-target_files.keys():
            (self.root/relative).unlink(missing_ok=True)
        for relative, content in target_files.items():
            if current_files.get(relative) != content:
                atomic_text(self.root/relative, content)
        if snapshot['source'] != self.model.source or files_changed:
            self.commit(self.parse(snapshot['source']))
            if files_changed:
                self.refresh_modules(current_files)
        if 'groups' in snapshot:
            self.persist('group_layout.json', snapshot['groups'])
        self.layout=copy.deepcopy(snapshot['layout'])
        self.persist('layout.json', self.layout)

    def branch_state(self, paths):
        return dict(parent=self.read_json('run-head.json', None), controls=self.controls.copy(),
                    extra={name: (self.root/name).read_text() if (self.root/name).is_file() else None
                           for name in paths})

    def branch_digest(self, branch):
        return self.hash(json.dumps(branch['extra'], sort_keys=True))

    def recover_checkout(self):
        from .project import atomic_text
        pending = self.meta/'checkout.pending'
        if not pending.exists():
            return
        for name, value in json.loads(pending.read_text()).items():
            path = (self.root/name).resolve()
            if not path.is_relative_to(self.root):
                raise GraphError('Invalid recovery path')
            if value is None:
                path.unlink(missing_ok=True)
            else:
                atomic_text(path, value)
        pending.unlink()

    @contextmanager
    def checkout_transaction(self, target):
        from .project import atomic_text
        extra = target['branch']['extra']
        names = {self.path.name, *extra, *target['files'], *self.graph_snapshot()['files']}
        for key in ('controls', 'layout', 'group_layout', 'run-head', 'edits'):
            names.add(str((self.meta/(key+'.json')).relative_to(self.root)))
        if any(not (self.root/name).resolve().is_relative_to(self.root) for name in names):
            raise GraphError('Invalid checkout path')
        self.persist('checkout.pending', self.branch_state(names)['extra'])
        revision = self.revision
        try:
            for name, text in extra.items():
                if text is None:
                    (self.root/name).unlink(missing_ok=True)
                else:
                    atomic_text(self.root/name, text)
            self.restore_graph_snapshot(target)
            self.controls = target['branch']['controls'].copy()
            self.persist('controls.json', self.controls)
            self.persist('run-head.json', target['branch']['parent'])
            self.refresh_modules([n for n in extra if n.endswith('.py')])
            yield
            (self.meta/'checkout.pending').unlink()
        except BaseException:
            self.recover_checkout()
            self.model = self.parse(self.path.read_text())
            self.disk_hash = self.hash(self.model.source)
            self.controls = self.read_json('controls.json', {})
            self.layout = self.read_json('layout.json', {})
            self.revision = revision
            self.state = {i: dict(status='stale', ports=[], outputs=[]) for i in self.model.instances}
            self.loaded_hash = None
            self.load_edits()
            raise

    def move_edit_history(self, direction):
        source=self.edit_undo if direction == 'undo' else self.edit_redo
        destination=self.edit_redo if direction == 'undo' else self.edit_undo
        if not source:
            return {'ok': False, 'can_undo': bool(self.edit_undo), 'can_redo': bool(self.edit_redo)}
        journal = self.read_json("edits.json", {})
        if journal and journal["head"] != self.edit_digest():
            raise GraphError("Canvas changed outside Graphimo. Reload from disk first.")
        current=self.graph_snapshot()
        if 'branch' in source[-1]:
            if 'preset_instances' in source[-1]:
                current['preset_instances'] = source[-1]['preset_instances']
            target = source[-1]['branch']
            current['branch'] = self.branch_state(target['extra'])
            if 'expected' in target and target['expected'] != self.branch_digest(current['branch']):
                raise GraphError('Addon files changed since checkout. Review them before undo or redo.')
            current['branch']['expected'] = self.branch_digest(target)
            with self.checkout_transaction(source[-1]):
                return self.finish_move(source, destination, current)
        self.restore_graph_snapshot(source[-1])
        return self.finish_move(source, destination, current)

    def finish_move(self, source, destination, current):
        source.pop()
        destination.append(current)
        del destination[:-self.edit_history_limit]
        self.save_edits()
        return {'ok': True, 'can_undo': bool(self.edit_undo), 'can_redo': bool(self.edit_redo)}
