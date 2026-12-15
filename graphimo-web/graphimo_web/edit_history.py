"""Project-local undo history. Python and the current layout always win on reopen."""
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
                # Imported Python modules stay in sys.modules until the kernel exits.
                self.clear_kernel()
        if 'groups' in snapshot:
            self.persist('group_layout.json', snapshot['groups'])
        self.layout=copy.deepcopy(snapshot['layout'])
        self.persist('layout.json', self.layout)

    def move_edit_history(self, direction):
        source=self.edit_undo if direction == 'undo' else self.edit_redo
        destination=self.edit_redo if direction == 'undo' else self.edit_undo
        if not source:
            return {'ok': False, 'can_undo': bool(self.edit_undo), 'can_redo': bool(self.edit_redo)}
        journal = self.read_json("edits.json", {})
        if journal and journal["head"] != self.edit_digest():
            raise GraphError("Canvas changed outside Graphimo. Reload from disk first.")
        current=self.graph_snapshot()
        self.restore_graph_snapshot(source[-1])
        source.pop()
        destination.append(current)
        del destination[:-self.edit_history_limit]
        self.save_edits()
        return {'ok': True, 'can_undo': bool(self.edit_undo), 'can_redo': bool(self.edit_redo)}
