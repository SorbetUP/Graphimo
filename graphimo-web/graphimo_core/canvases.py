"""One active canvas per collection. A canvas directory moves with its history."""
from contextlib import asynccontextmanager
import asyncio
import json
import os
from pathlib import Path
import secrets
import shutil
import tempfile
import uuid

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from filelock import FileLock

from .new import TEMPLATE
from .project import Project, atomic_text
from .source import GraphError


class Canvases:
    def __init__(self, root, limit):
        self.root = Path(root).resolve(strict=True)
        self.limit = limit
        self.token = None
        self.pool = {}
        self.active = None
        self.writer = FileLock(self.root / '.canvases.lock')
        self.requests = 0
        self.drained = None

    def path(self, name):
        if not isinstance(name, str) or not name or '\\' in name:
            raise GraphError('Invalid canvas name')
        path = self.root
        for part in name.split('/'):
            if not part.strip() or part.startswith('.') or ':' in part or not part.isprintable():
                raise GraphError('Use a relative folder/name')
            if (path / '.canvas-id').exists():
                raise GraphError('Use a folder outside the canvas')
            path /= part
            if path.is_symlink():
                raise GraphError('Canvas links are unsupported')
        return path

    @staticmethod
    def entry(folder):
        marker = folder / '.canvas-entry'
        if marker.is_symlink():
            raise GraphError('Invalid entry point')
        name = marker.read_text() if marker.exists() else 'main.py'
        path = folder / name
        if path.name != name or path.suffix != '.py' or path.is_symlink() or not path.is_file():
            raise GraphError('Missing Python entry point')
        return path

    def adopt(self, name):
        from .groups import local_imports
        from .source import ProjectSource
        path = self.path(name)
        folder = path.parent
        if folder == self.root or not path.is_file() or path.suffix != '.py':
            raise GraphError('Place a Graphimo Python project in its own collection subfolder')
        if any(folder.rglob('.canvas-id')) or (folder / '.graphimo').is_symlink():
            raise GraphError('Folder already contains a canvas or linked metadata')
        source = path.read_text()
        ProjectSource(source, local_imports(source, folder))
        marker = folder / '.canvas-entry'
        if marker.exists() or marker.is_symlink():
            raise GraphError('Entry marker already exists')
        atomic_text(marker, path.name)
        try:
            atomic_text(folder / '.canvas-id', uuid.uuid4().hex)
        except Exception:
            marker.unlink()
            raise
        return folder

    @staticmethod
    def _metadata(entry, filename):
        path = entry.parent / '.graphimo' / entry.stem / filename
        if path.resolve() != path:
            raise GraphError('Linked canvas metadata is unavailable')
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise GraphError('Invalid canvas metadata')
        return data

    def preview_history(self, name, ident):
        entry = self.entry(self.change('open', name))
        records = self._metadata(entry, 'history.json').get(ident, [])
        if not isinstance(records, list):
            raise GraphError('Invalid block history')
        return [dict(run=r.get('run_id'), at=r.get('at'),
                     values=[str(port.get('text') or port.get('summary') or port.get('type') or '')[:500]
                             for port in r['ports'] if isinstance(port, dict)])
                for r in reversed(records) if isinstance(r, dict) and isinstance(r.get('ports'), list)]

    def preview(self, name):
        """Read a saved graph without creating a Project, registry or kernel."""
        from .groups import local_imports
        from .source import ProjectSource
        folder = self.change('open', name)
        source = self.entry(folder).read_text(encoding='utf-8')
        try:
            model = ProjectSource(source, local_imports(source, folder))
            nodes = [dict(id=i, name=model.instances[i].function) for i in model.order()]
            result = dict(source=source, nodes=nodes, edges=model.edges())
            try:
                layout = self._metadata(self.entry(folder), 'layout.json')
                for node in nodes:
                    node['position'] = layout.get(node['id'])
            except (OSError, ValueError, GraphError):
                result['layout_error'] = True
            return result
        except (GraphError, SyntaxError, OSError, ValueError) as exc:
            return dict(source=source, error=str(exc))

    def names(self):
        for base, folders, files in os.walk(self.root):
            folders[:] = [f for f in folders if not f.startswith('.') and f != '__pycache__']
            if '.canvas-id' in files:
                folders.clear()
                if 'main.py' in files or '.canvas-entry' in files:
                    yield Path(base).relative_to(self.root).as_posix()

    def import_file(self, name, filename, source):
        from .source import ProjectSource
        if (not isinstance(filename, str) or Path(filename).name != filename
                or not filename.endswith('.py') or filename.startswith('.') or '\\' in filename):
            raise GraphError('Invalid Python filename')
        if not isinstance(source, str):
            raise GraphError('Expected UTF-8 Python')
        ProjectSource(source)
        dest = self.path(name)
        if dest.exists():
            raise GraphError('Name already in use')
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix='.new-') as tmp:
            stage = Path(tmp) / 'canvas'
            stage.mkdir()
            (stage / filename).write_bytes(source.encode())
            (stage / '.canvas-entry').write_text(filename)
            (stage / '.canvas-id').write_text(uuid.uuid4().hex)
            stage.rename(dest)
        return dest

    def change(self, op, name, target=None, *, source=None):
        with self.writer:
            if op == 'upload':
                return self.import_file(name, target, source)
            if op == 'import':
                return self.adopt(name)
            src = self.path(name)
            if op != 'create':
                for file in (self.entry(src), src / '.canvas-id'):
                    if file.is_symlink() or not file.is_file():
                        raise GraphError('Unknown canvas')
            if op == 'open':
                return src
            if op not in ('move', 'duplicate', 'create'):
                raise GraphError('Unknown canvas action')
            dest = src if op == 'create' else self.path(target)
            if dest.exists():
                raise GraphError('Name already in use')
            dest.parent.mkdir(parents=True, exist_ok=True)
            if op == 'move':
                if self.active and self.active.root == src:
                    raise GraphError('Open another canvas before moving this one')
                from .groups import shared_module
                for link in src.glob("shared_*.py"):
                    if shared_module(src, link) and (dest / os.readlink(link)).resolve() != link.resolve():
                        raise GraphError("Moving would break a shared import. Duplicate for an independent copy.")
                src.rename(dest)
                return dest
            with tempfile.TemporaryDirectory(dir=dest.parent, prefix='.new-') as tmp:
                stage = Path(tmp) / 'canvas'
                if op == 'duplicate':
                    with FileLock(src / '.graphimo/write.lock'):
                        def ignore(directory, names):
                            excluded = shutil.ignore_patterns('__pycache__', 'pycache-runtime',
                                                              '.venv', '.git', 'write.lock')(directory, names)
                            from .groups import shared_module
                            if any((Path(directory)/n).is_symlink() and not shared_module(src, Path(directory)/n)
                                   for n in names if n not in excluded):
                                raise GraphError('Cannot duplicate symbolic links')
                            return excluded
                        shutil.copytree(src, stage, copy_function=self.copy,
                                        ignore=ignore)
                else:
                    stage.mkdir()
                    (stage / 'main.py').write_text(TEMPLATE)
                (stage / '.canvas-id').write_text(uuid.uuid4().hex)
                stage.rename(dest)
            return dest

    @staticmethod
    def copy(source, destination):
        p = Path(source)
        if p.is_symlink():
            from .groups import shared_module
            if shared_module(p.parent, p):
                return shutil.copy2(p.resolve(), destination)
            raise GraphError('Cannot duplicate linked files')
        if len(p.parts) >= 6 and p.parts[-6] == '.graphimo' and p.parts[-4:-2] == ('artifacts', 'objects'):
            try:
                os.link(p, destination)
                return destination
            except OSError:
                pass
        return shutil.copy2(p, destination)

    def running_names(self):
        names = []
        for project, _app, _token in list(self.pool.values()):
            if project.busy:
                try:
                    names.append(project.root.relative_to(self.root).as_posix())
                except ValueError:
                    pass
        return sorted(names)

    def activate(self, folder):
        from .server import create_app
        canvas_id = (folder / '.canvas-id').read_text().strip()
        if canvas_id in self.pool:
            project, app, token = self.pool[canvas_id]
        else:
            project = Project(self.entry(folder), self.limit)
            project.store.shared_objects = self.root / '.objects'
            project.viewport_id = canvas_id
            token = secrets.token_urlsafe(32)
            app = create_app(project, token=token, collection=self)
            self.pool[canvas_id] = (project, app, token)
        self.active, self.app, self.token = project, app, token
        try:
            atomic_text(self.root / '.last-canvas', folder.relative_to(self.root).as_posix())
        except OSError:
            pass

    def serve(self):
        names = sorted(self.names())
        try:
            last = (self.root / '.last-canvas').read_text()
        except (OSError, UnicodeError):
            last = None
        if names:
            self.activate(self.change('open', last if last in names else names[0]))
        else:
            self.activate(self.change('create', 'Untitled'))

        @asynccontextmanager
        async def lifespan(app):
            try:
                yield
            finally:
                for project, canvas_app, _token in list(self.pool.values()):
                    canvas_app.state.remote.close()
                    project.close()

        outer = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
        outer.mount('/', self)
        return outer

    def _target_app(self, scope):
        headers = scope.get('headers') or ()
        for k, v in headers:
            if k == b'x-graphimo-canvas':
                cid = v.decode('latin-1').strip()
                entry = self.pool.get(cid)
                if entry is not None:
                    return entry[1]
        query = scope.get('query_string') or b''
        if query:
            from urllib.parse import parse_qs
            cid = parse_qs(query.decode('latin-1')).get('canvas', [''])[0].strip()
            if cid and cid in self.pool:
                return self.pool[cid][1]
        return self.app

    async def __call__(self, scope, receive, send):
        # Static frontend assets never access a project's mutable state.
        if scope['type'] == 'http' and scope['path'].startswith('/assets/'):
            return await self.app(scope, receive, send)
        # Allow switching/opening/creating canvases while other canvases run in parallel.
        # Route directly to the requested canvas app when X-Graphimo-Canvas (or ?canvas=) is provided.
        target = self._target_app(scope)
        exclusive = scope['path'] == '/api/canvases' and scope.get('method') == 'POST'
        if exclusive and self.requests > 0 and self.drained is None:
            self.drained = asyncio.Event()
            try:
                await asyncio.wait_for(self.drained.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                pass
            finally:
                self.drained = None
        if self.requests < 0 or (exclusive and self.requests):
            if scope['type'] == 'websocket':
                await send({'type': 'websocket.close', 'code': 1013})
            else:
                await JSONResponse({'detail': 'Canvas in use. Retry.'}, 409)(scope, receive, send)
            return
        self.requests += -1 if exclusive else 1
        try:
            await target(scope, receive, send)
        finally:
            self.requests += 1 if exclusive else -1
            if self.requests == 0 and self.drained is not None:
                self.drained.set()
