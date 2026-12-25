"""Local-first HTTP API and static web app, without public network exposure."""

from __future__ import annotations
import argparse
import secrets
import threading
import webbrowser
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException, WebSocket
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from .project import BLOCK_ROLES, Project
from .source import GraphError
from .scopes import ScopeManager
from .extensions import ExtensionManager
from . import presets
from .python_export import python_project_archive


def artifact_roles(history):
    """Recover semantic roles for legacy artifact manifests stored as generic files."""
    roles = {}
    for records in history.values():
        for record in records:
            if record.get("artifact"):
                roles.setdefault(record["artifact"], "checkpoint")
            if record.get("output_artifact"):
                roles.setdefault(record["output_artifact"], "run-output")
    return roles


def create_app(project: Project, token=None, *, collection=None):
    if 'graphimo_web.controls' in project.model.source:
        from .migrate import migrate_project
        migrate_project(project)
    token = token or secrets.token_urlsafe(32)

    remote = None

    @asynccontextmanager
    async def lifespan(app):
        yield
        if remote:
            remote.close()
        project.close()

    app = FastAPI(
        title="Graphimo", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    import os
    dev = os.getenv("GRAPHIMO_DEV") == "1"
    web = Path(__file__).parent / "web"
    from .frontend import CanvasAssets
    assets = getattr(collection, 'assets', None)
    if assets is None:
        assets = CanvasAssets(web, dev)
        if collection is not None:
            collection.assets = assets

    @app.get("/assets/{name}")
    def canvas_asset(name: str):
        return assets.response(name)

    scopes = ScopeManager(project)
    library = Path.home() / ".graphimo" / "library"

    libraries = {"Personal": library}
    if collection is not None:
        folder = project.root.parent
        while folder.is_relative_to(collection.root):
            label = "Collection" if folder == collection.root else folder.relative_to(collection.root).as_posix()
            libraries["Project · " + label] = folder / ".components"
            folder = folder.parent

    libraries["Canvas"] = project.meta / ".components"
    extensions = ExtensionManager(project, libraries)
    viewer_pages = set()
    provider_folders = {}
    for name, plugin in extensions.plugins.items():
        try:
            components = getattr(plugin, "component_dir", None)
            if components:
                folder = Path(components)
                if folder.is_symlink() or not folder.is_dir():
                    raise GraphError("Component directory unavailable")
                provider_folders["Addon · " + name] = folder
            directory = getattr(plugin, "web_dir", None)
            if directory:
                prefix = f"/addons/{name}"
                app.mount(prefix, StaticFiles(directory=directory))
                viewer_pages.add(prefix + "/index.html")
        except Exception as exc:
            extensions.errors[name] = str(exc)

    from .addons import enabled
    from .remote import RemoteManager, register_routes
    remote = RemoteManager(project, extensions.plugins,
                           restore_root=None if collection is None else collection.root / "restored")
    register_routes(app, remote)
    app.state.remote = remote

    @app.post("/api/addon-action/{name}")
    def addon_action(name: str, data: dict):
        plugin = extensions.plugins.get(name)
        data = dict(data, entry=project.path.name)
        handler = getattr(plugin, 'project_action', None)
        if not handler:
            raise GraphError('Action unavailable')
        with project.lock, project.writer:
            project.check_idle()
            project.check_disk()
            try:
                return handler(project.root, data)
            except Exception as exc:
                raise GraphError(str(exc)) from exc

    @app.websocket("/terminal")
    async def terminal(socket: WebSocket):
        from .terminal import serve_terminal
        await serve_terminal(socket, project.root, token)

    @app.middleware("http")
    async def security(request: Request, call_next):
        host = request.headers.get("host", "").split(":")[0]
        if host not in ("127.0.0.1", "localhost", "testserver"):
            return JSONResponse({"detail": "Invalid host"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin != f"http://{request.headers.get('host')}":
            return JSONResponse({"detail": "Invalid origin"}, status_code=403)
        if (
            request.url.path.startswith("/api/")
            and request.url.path != "/api/bootstrap"
            and not secrets.compare_digest(request.headers.get("x-graphimo-token", ""), token)
        ):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        if "Content-Security-Policy" not in response.headers:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-src 'self'; frame-ancestors 'none'"
            )
        if request.url.path in viewer_pages:
            response.headers["Content-Security-Policy"] = response.headers["Content-Security-Policy"].replace("frame-ancestors 'none'", "frame-ancestors 'self'")
        return response

    @app.exception_handler(GraphError)
    @app.exception_handler(RuntimeError)
    @app.exception_handler(ValueError)
    @app.exception_handler(KeyError)
    @app.exception_handler(SyntaxError)
    async def bad(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.get("/")
    def index():
        return assets.page()

    @app.get("/api/bootstrap")
    def bootstrap():
        return {"token": token, "collection": collection is not None, "canvas": project.viewport_id,
                "interface_notice": assets.notice}

    if collection is not None:
        @app.get("/api/canvases")
        def canvases():
            return dict(active=project.root.relative_to(collection.root).as_posix(),
                        names=sorted(collection.names()),
                        running=collection.running_names())

        @app.get("/api/canvases/preview")
        def preview_canvas(name: str, block: str = ""):
            try:
                if block:
                    return collection.preview_history(name, block)
                return collection.preview(name)
            except (OSError, ValueError) as exc:
                raise GraphError(str(exc)) from exc

        @app.post("/api/canvases")
        def change_canvas(data: dict):
            try:
                op = data["op"]
                if op in ("create", "open"):
                    if op == "open" and "canvas" in data:
                        matches = [name for name in collection.names()
                                   if (collection.path(name) / ".canvas-id").read_text().strip() == data["canvas"]]
                        if len(matches) != 1:
                            raise GraphError("Canvas missing or identifier duplicated")
                        data["name"] = matches[0]
                    folder = collection.change(op, data["name"], data.get("target"), source=data.get("source"))
                    collection.activate(folder)
                    return dict(ok=True, canvas=collection.active.viewport_id, token=collection.token)
                with project.lock:
                    project.check_idle()
                    project.check_disk()
                    collection.change(op, data["name"], data.get("target"), source=data.get("source"))
                return dict(ok=True)
            except OSError as exc:
                raise GraphError(str(exc)) from exc

    @app.get("/widget-frame/{mode}")
    def widget_frame(mode: str):
        if mode not in ("local", "network"):
            raise HTTPException(404)
        script = (web / "widget-frame.js").read_text(encoding="utf-8")
        nonce = secrets.token_urlsafe(18)
        remote = " https:" if mode == "network" else ""
        policy = (
            f"default-src 'none'; script-src 'nonce-{nonce}' blob:{remote}; "
            f"style-src 'unsafe-inline'{remote}; img-src data: blob:{remote}; "
            f"font-src data:{remote}; media-src data: blob:{remote}; "
            f"connect-src {'https:' if mode == 'network' else chr(39) + 'none' + chr(39)}; "
            "object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-scripts"
        )
        html = f'<!doctype html><meta charset="utf-8"><style>html,body{{margin:0;padding:0;background:transparent;color:#89929d;font:13px system-ui}}#widget-root{{padding:6px;overflow-wrap:anywhere;box-sizing:border-box}}button,input,select{{font:inherit}}</style><div id="widget-root"></div><script nonce="{nonce}">{script}</script>'
        return HTMLResponse(
            html, headers={"Content-Security-Policy": policy, "Referrer-Policy": "no-referrer"}
        )

    @app.get("/vendor/plotly.js")
    def plotly_js():
        try:
            import importlib.util

            spec = importlib.util.find_spec("plotly")
            p = Path(spec.origin).parent / "package_data" / "plotly.min.js"
            if not p.is_file():
                raise FileNotFoundError()
            return FileResponse(p, media_type="application/javascript")
        except Exception:
            raise HTTPException(404, "Install the optional plotly package")

    @app.post("/api/group/create")
    def group_create(data: dict):
        with project.lock, project.writer:
            return scopes.create(data["name"], data.get("parent"))

    @app.post("/api/group/from-selection")
    def group_from_selection(data: dict):
        with project.lock, project.writer:
            return scopes.create_from_selection(data["name"], data.get("ids"), data.get("parent"))

    @app.post("/api/group/view")
    def group_view(data: dict):
        with project.lock:
            return scopes.view(data["scope"], data.get("owner"))

    @app.post("/api/group/edit/{op}")
    def group_edit(op: str, data: dict):
        with project.lock, project.writer:
            return scopes.edit(data["scope"], op, data)

    @app.post("/api/group/layout")
    def group_layout(data: dict):
        with project.lock, project.writer:
            if "positions" in data:
                return project.move_blocks(data, data["scope"])
            scopes.layout(
                data["scope"],
                data["id"],
                float(data["x"]),
                float(data["y"]),
                data.get("width"),
                data.get("height"), role=data.get("role"),
            )
            return {"ok": True}

    @app.get("/api/library")
    def personal_blocks():
        return {key: extensions.components.functions(folder) for key, folder in (libraries | provider_folders).items()}

    def library_folder(data):
        folder = libraries.get(data.get("scope", "Personal"))
        if folder is None or folder.is_symlink():
            raise GraphError("Unknown library scope")
        return folder

    @app.post("/api/library/save")
    def save_block(data: dict):
        with project.lock:
            project.check_disk()
            block = project.model.definitions[data["name"]]
            if block.kind == "meta" and block.scope:
                meta = extensions.load(block.scope)
                source = extensions.module_path(meta).read_text(encoding="utf-8")
                library = library_folder(data)
                library.mkdir(parents=True, exist_ok=True)
                file = library / (block.name + ".py")
                extensions.components.publish(file, source.rstrip() + "\n")
                return personal_blocks()
            if block.imported or block.kind != "node":
                raise GraphError("Only local Python functions can be saved")
            library = library_folder(data)
            library.mkdir(parents=True, exist_ok=True)
            file = library / (block.name + ".py")
            from .source import extract_module_dependencies
            deps = extract_module_dependencies(project.model.source, [block.source])
            source = (deps + "\n" if deps else "") + block.source.rstrip() + "\n"
            extensions.components.publish(file, source)
            return personal_blocks()

    @app.post("/api/library/share")
    def share_component(data: dict):
        with project.lock:
            plugin = extensions.plugin(extensions.load(data["id"]))
            extensions.components.share(plugin.id, data["key"], data["component"], library_folder(data))
            return {"ok": True}

    @app.post("/api/library/add")
    def add_personal_block(data: dict):
        name = data["name"]
        provider = provider_folders.get(data.get("scope"))
        library = provider or library_folder(data)
        if provider and data.get("linked"):
            raise GraphError("Addon components are inserted as independent Python code")
        if name not in extensions.components.functions(library):
            raise GraphError("Unknown library block")
        file = library / (name + ".py")
        with project.lock, project.writer:
            source = file.read_text(encoding="utf-8")
            created = None
            if data.get("linked"):
                import os
                from .groups import shared_module
                if collection is None or library.parent not in project.root.parents or library.name != ".components":
                    raise GraphError("Only ancestor project libraries can be linked")
                link = project.root / ("shared_" + name + ".py")
                if not link.is_symlink():
                    try:
                        link.symlink_to(os.path.relpath(file, project.root))
                        created = link
                    except OSError as exc:
                        raise GraphError("Cannot create shared module. Use an independent copy instead.") from exc
                if not shared_module(project.root, link) or link.resolve() != file:
                    if created:
                        created.unlink()
                    raise GraphError("Conflicting shared module")
                source = f"from {link.stem} import {name}"
            try:
                return dict(id=scopes.add_definition(name, source, x=data.get("x", 80), y=data.get("y", 80),
                                                     role=data.get("role")))
            except Exception:
                if created and created.is_symlink() and created.resolve() == file:
                    created.unlink()
                raise

    @app.get("/api/presets")
    def presets_catalog():
        return presets.catalog(extensions.plugins)

    @app.post("/api/presets/install")
    def preset_install(data: dict):
        with project.lock, project.writer:
            return presets.install(project, data["id"], minimum_y=int(data.get("top", 100)))

    @app.get("/api/addons")
    def addons():
        return extensions.catalog()

    @app.post("/api/addon-package")
    def addon_package(data: dict):
        from .addon_packages import manage
        with project.lock:
            project.check_idle()
            try:
                return manage(data)
            except Exception as exc:
                raise GraphError(str(exc)) from exc

    @app.post("/api/addon-folder")
    def addon_folder(data: dict):
        from .addon_packages import change_folder
        try:
            return change_folder(data)
        except (OSError, ValueError, TypeError) as exc:
            raise GraphError(str(exc)) from exc

    @app.get("/api/addon-settings")
    def addon_settings():
        from importlib.metadata import entry_points
        packages = {}
        names = set(extensions.plugins) | set(extensions.errors)
        names.update(project.disabled_addons)
        for group in ('graphimo.addons',):
            for ep in entry_points(group=group):
                names.add(ep.name)
                if ep.dist:
                    packages[ep.name] = dict(name=ep.dist.name, version=ep.dist.version)
        disabled = project.read_json('disabled-addons.json', [])
        from .addons import local_folders
        try:
            folders = local_folders()
        except (OSError, ValueError):
            folders = []
        return dict(folders=folders, disabled=disabled, dev=dev, activeDisabled=sorted(project.disabled_addons),
                    items=[dict(id=name, package=packages.get(name),
                                requires=list(getattr(extensions.plugins.get(name), 'requires_addons', ())),
                                locked=not enabled(name), error=extensions.errors.get(name))
                           for name in sorted(names)])

    @app.post("/api/addon-settings")
    def configure_addons(data: dict):
        with project.lock, project.writer:
            project.check_idle()
            settings = addon_settings()
            if settings['disabled'] != data['expected']:
                raise GraphError('Preferences changed. Reopen Addons.')
            disabled = set(data['disabled'])
            allowed = {item['id'] for item in settings['items'] if not item['locked']}
            if not (disabled ^ set(settings['disabled'])) <= allowed:
                raise GraphError('Unknown or locked addon')
            project.persist('disabled-addons.json', sorted(disabled))
            return dict(ok=True)

    @app.post("/api/observers")
    def observers(data: dict):
        from .addons import observer_examples
        with project.lock, project.writer:
            ident = data['id']
            if ident not in project.model.instances:
                raise GraphError('Unknown block')
            name = project.model.instances[ident].function
            config = project.read_json('observers.json', {})
            current = config.get(ident, config.get(name, {}))
            if 'settings' not in data:
                return dict(settings=current, examples=observer_examples(extensions.plugins))
            project.check_idle()
            project.check_disk()
            project.check_edit_revision('source', data)
            if current != data['expected']:
                raise GraphError('Observers changed. Reopen to review.')
            settings = data['settings']
            if not isinstance(settings, dict) or not all(isinstance(v,dict) for v in settings.values()):
                raise GraphError('Expected an object of observer settings')
            config[ident] = settings
            project.persist('observers.json', config)
            project.refresh_observers()
            return {'ok': True}

    @app.post("/api/meta/create")
    def meta_create(data: dict):
        with project.lock, project.writer:
            return extensions.create(
                data["dialect"], data["name"], data.get("options", {}), data.get("parent"), data.get("x", 80), data.get("y", 80)
            )

    @app.post("/api/meta/view")
    def meta_view(data: dict):
        with project.lock:
            return extensions.view(data["id"], data.get("scope", "forward"))

    @app.post("/api/meta/prepare")
    def meta_prepare(data: dict):
        with project.lock:
            plugin = extensions.plugin(extensions.load(data["id"]))
            if not hasattr(plugin, "prepare"):
                raise GraphError("This addon does not support source transformations.")
            saved = extensions.components.entries(plugin.id)
            data['_interpreter'] = project.kernel.python
        return plugin.prepare(data, saved)

    @app.post("/api/meta/edit/{op}")
    def meta_edit(op: str, data: dict):
        with project.lock, project.writer:
            return extensions.edit(data["id"], op, data)

    @app.post("/api/meta/layout")
    def meta_layout(data: dict):
        with project.lock, project.writer:
            extensions.layout(
                data["id"], data["scope"], data["element"], float(data["x"]), float(data["y"])
            )
            return {"ok": True}

    @app.post("/api/meta/inspect")
    def meta_inspect(data: dict):
        return extensions.inspect(data["id"], data["instance"], data.get("options", {}))

    @app.post("/api/widget")
    def widget(data: dict):
        project.widget_action(
            data["id"],
            data.get("state"),
            bool(data.get("click")),
            data.get("custom"),
            data.get("buffer_paths"),
            data.get("buffers"),
        )
        return {"ok": True}

    @app.get("/api/state")
    def state():
        return project.view()

    @app.post("/api/source/module")
    def imported_module_source(data: dict):
        with project.lock:
            return project.imported_module_source(data["id"], data.get("scope"))

    @app.get("/api/export/python")
    def export_python():
        with project.lock:
            archive = python_project_archive(project)
        return Response(
            archive,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="graphimo-python-project.zip"'},
        )

    @app.post("/api/edit/{op}")
    def edit(op: str, data: dict):
        return project.edit(op, data)

    @app.post("/api/run")
    def run(data: dict):
        run_id = project.run(
            data.get("id"), bool(data.get("force", False)), bool(data.get("parallel", False)), cascade=data.get("cascade", True)
        )
        return {"ok": True, "run_id": run_id}

    @app.post("/api/control")
    def control(data: dict):
        return project.set_control(data["id"], data["name"], data["value"])

    @app.post("/api/restore")
    def restore(data: dict):
        project.restore(data["id"], data["version"])
        return {"ok": True}

    @app.get("/api/log-image/{key}")
    def log_image(key: str):
        with project.lock:
            return {"src": project.log_images.get(key)}

    @app.get("/api/experiments")
    def experiments_list():
        from .experiments import recent
        return recent(project)

    @app.post("/api/experiments/annotate")
    def annotate_run(data: dict):
        from .experiments import annotate
        return annotate(project, data["run_id"], data["fields"], data.get("expected", {}))

    @app.post("/api/experiments/variant")
    def variant(data: dict):
        return project.run_variants(data)

    @app.post("/api/experiments/checkout")
    def checkout_run(data: dict):
        from .experiments import checkout
        return checkout(project, data["run_id"], data["revision"], data.get("restore_results") is True,
                        expected_head=data.get("expected_head", ...))

    @app.post("/api/experiments/series")
    def run_series(data: dict):
        from .experiments import series
        with project.lock:
            return series(project, data['run_id'])

    @app.post("/api/experiments/compare")
    def compare_runs(data: dict):
        from .experiments import compare
        return compare(project, data["earlier"], data["later"])

    @app.get("/api/experiments/{run_id}/python")
    def run_python(run_id: str, workspace: bool = False):
        from .experiments import archive
        return Response(archive(project, run_id, workspace=workspace), media_type="application/zip")

    @app.post("/api/experiments/block")
    def history_block(data: dict):
        import json
        from .experiments import read, series
        with project.lock, project.writer:
            project.check_edit_revision('source', {'revision': data['revision']})
            if data.get('local') is True:
                from .experiments import LOCAL_RUNS
                return dict(id=scopes.add_definition('local_experiments', LOCAL_RUNS,
                            x=data.get('x', 80), y=data.get('y', 80)))
            ids = data['runs']
            if not isinstance(ids, list) or not ids:
                raise GraphError('Select at least one experiment')
            rows = []
            for key in dict.fromkeys(ids):
                run = read(project, key)
                if run['status'] == 'running':
                    raise GraphError('Wait for the run to finish')
                row = {k: run[k] for k in ('id', 'parent', 'started', 'status', 'source',
                       'canvas', 'name', 'note', 'group', 'controls', 'results', 'variant') if k in run}
                row['series'] = series(project, key)
                rows.append(row)
            # Freeze portable data so the program never reads its own changing history.
            payload = json.dumps(rows, separators=(',', ':'), allow_nan=False)
            name = 'experiments_' + project.hash(payload)[:12]
            if name in project.model.definitions:
                raise GraphError('This selection already exists as ' + name)
            from .experiments import frozen_reader
            source = frozen_reader(project, name, payload)
            return dict(id=scopes.add_definition(name, source, x=data.get('x', 80), y=data.get('y', 80)))

    @app.post("/api/experiment")
    def experiment(data: dict):
        from .experiments import read
        with project.lock:
            return read(project, data["run_id"], data.get("source", False))

    @app.get("/api/step-file/{ident}/{version}")
    def step_file(ident: str, version: str):
        attachment = project.snapshot_preview(ident, version).get('attachment')
        if not attachment:
            raise GraphError('No file for this step')
        ref = project.store.get(attachment['id'])
        path = project.store._verified_blob(ref.manifest['blob'])
        return FileResponse(path, filename=attachment['name'], media_type='application/octet-stream')

    @app.post("/api/step-resource")
    def reuse_step(data: dict):
        import os
        import tempfile
        with project.lock, project.writer:
            project.check_idle()
            entry = project.snapshot_preview(data["id"], data["version"])
            attachment = entry.get("attachment")
            if not attachment:
                raise GraphError("No file for this step")
            ref = project.store.get(attachment["id"])
            digest = ref.manifest["blob"]
            name = attachment["name"]
            if Path(name).name != name or name in (".", ".."):
                raise GraphError("Invalid resource name")
            root = project.root
            if data.get("canvas"):
                if collection is None:
                    raise GraphError("Unknown collection")
                root = collection.change("open", data["canvas"])
            directory = root / "resources" / digest
            if directory.resolve() != directory:
                raise GraphError("Resource links are unsupported")
            directory.mkdir(parents=True, exist_ok=True)
            dest = directory / name
            if dest.is_symlink():
                raise GraphError("Resource links are unsupported")
            if dest.exists():
                if not dest.is_file() or project.store._file_digest(dest) != digest:
                    raise GraphError("Resource was edited. Existing file preserved.")
            else:
                with tempfile.TemporaryDirectory(dir=directory) as tmp:
                    staged = Path(tmp) / name
                    project.store.materialize(ref, staged)
                    os.link(staged, dest)
            return dict(path=dest.relative_to(root).as_posix(), sha256=digest, run=entry['run_id'])

    @app.post("/api/progress")
    def progress(data: dict):
        return project.progress(data["id"], data["run_id"], data.get("offset"))

    @app.post("/api/history")
    def history(data: dict):
        return project.snapshot_history(data["id"], data.get("before"), data.get("run_id"))

    @app.post("/api/snapshot")
    def snapshot(data: dict):
        return project.snapshot_preview(data["id"], data["version"])

    @app.post("/api/artifacts")
    def artifacts(data: dict):
        with project.lock:
            page = project.store.list(
                kind=data.get("kind"),
                parent_id=data.get("parent_id"),
                pinned=data.get("pinned"),
                cursor=data.get("cursor"),
                limit=data.get("limit", 64),
            )
            roles = artifact_roles(project.history)
            for item in page["items"]:
                if item.get("kind") == "file":
                    item["kind"] = roles.get(item.get("artifact_id"), "file")
            return page

    @app.post("/api/layout")
    def layout(data: dict):
        if "positions" in data:
            return project.move_blocks(data)
        project.set_layout(
            data["id"],
            float(data["x"]),
            float(data["y"]),
            width=data.get("width"),
            height=data.get("height"), role=data.get("role"),
        )
        return {"ok": True}

    @app.post("/api/layout/auto")
    def layout_auto():
        return project.auto_layout()

    @app.post("/api/reload")
    def reload():
        project.reload()
        return {"ok": True}

    @app.get("/api/interpreter")
    def interpreter():
        import sys
        registry = Path.home()/'.conda'/'environments.txt'
        try:
            roots = registry.read_text().splitlines()
        except (OSError, UnicodeError):
            roots = []
        paths = [Path(root)/('python.exe' if os.name == 'nt' else 'bin/python')
                 for root in roots if Path(root).is_absolute()]
        return dict(current=project.kernel.python, default=sys.executable,
                    choices=sorted({str(path) for path in paths if path.is_file()}))

    @app.post("/api/interpreter")
    def select_interpreter(data: dict):
        import subprocess
        from .project import atomic_text
        path = Path(data.get('python', '')).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise GraphError('Choose an absolute path to Python.')
        try:
            check = subprocess.run([str(path), '-I', '-c',
                'import sys; assert sys.version_info >= (3,10); import ipykernel, cloudpickle'],
                capture_output=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GraphError(str(exc)) from exc
        if check.returncode:
            raise GraphError('Python 3.10+, ipykernel and cloudpickle are required. ' +
                             check.stderr.decode(errors='replace')[-300:])
        with project.lock:
            project.check_idle()
            if project.kernel.python != str(path):
                atomic_text(project.python_setting, str(path))
                project.reset()
                project.kernel.python = str(path)
        return interpreter()

    @app.post("/api/reset")
    def reset():
        project.reset()
        return {"ok": True}

    @app.post("/api/interrupt")
    def interrupt(data: dict = {}):
        result = project.interrupt(force=bool((data or {}).get("force")))
        return {"ok": True, **(result or {})}

    app.mount("/assets", StaticFiles(directory=web), name="assets")
    # Agent writes share the same lock, validation and history as canvas actions.
    # A fresh session ID prevents replay against another project after restart.
    session = secrets.token_hex(12)

    @app.get("/api/canvas")
    def canvas_snapshot(mode: str = "full", q: str = "", source: bool = False):
        with project.lock:
            if mode == "head":
                graph = dict(revision=project.revision, busy=project.busy)
            elif mode == "brief":
                graph = project.brief(q, source=source)
                if q:
                    graph["library"] = {scope: hits for scope, names in personal_blocks().items()
                                        if (hits := [n for n in names if q.casefold() in n.casefold()])}
            elif mode == "full":
                graph = project.view()
            else:
                raise GraphError("Expected full, brief or head")
            result = dict(session=session, graph=graph, compact_api=True, head=project.read_json("run-head.json", None))
            if mode == "full":
                result.update(block_roles=BLOCK_ROLES, addons=extensions.catalog())
            return result

    @app.post("/api/canvas")
    def canvas_action(data: dict):
        actor = data.get("actor")
        if not isinstance(actor, str) or not actor.isprintable() or not 1 <= len(actor.strip()) <= 64:
            raise GraphError("Specify a short agent name")
        action = data["action"]
        payload = data["payload"]
        if not isinstance(payload, dict) or not isinstance(action, str):
            raise GraphError("Expected an action and a payload object")
        handlers = {
            "library/add": add_personal_block, "library/save": save_block,
            "group/create": group_create, "group/from-selection": group_from_selection,
            "meta/create": meta_create, "meta/edit/save_model": lambda d: meta_edit("save_model", d),
            "layout": lambda d: layout({**d, "revision": project.revision}) if "positions" in d else layout(d),
            "layout/auto": lambda _d: project.auto_layout(),
            "run": run,
        }
        with project.lock, project.writer:
            if data.get("session") != session or data.get("revision") != project.revision:
                raise HTTPException(409, "Canvas changed. Read the canvas again and reconcile edits.")
            if action.startswith("edit/"):
                op = action.removeprefix("edit/")
                if op in ("undo", "redo"):
                    raise GraphError("History is shared. Undo from the canvas.")
                result = group_edit(op, payload) if payload.get("scope") else edit(op, payload)
            elif action == "experiments/checkout":
                if "expected_head" not in payload or payload["expected_head"] != project.read_json("run-head.json", None):
                    raise HTTPException(409, "Run history changed. Read the canvas again.")
                result = checkout_run({**payload, "revision": project.revision})
            elif action == "experiments/annotate":
                result = annotate_run(payload)
            elif action in handlers:
                result = handlers[action](payload)
            else:
                raise GraphError("Unknown canvas action")
            is_run = action == "run"
            run_id = payload.get("run_id") if action.startswith("experiments/") else None
            project.log(
                (payload.get("id") or "system") if is_run else "system",
                f"{actor} · {action} · revision {project.revision}",
                kind="agent", actor=actor, run_id=result["run_id"] if is_run else run_id,
            )
            if action == "library/save":
                result = {"name": payload["name"], "scope": payload.get("scope", "Personal")}
            return dict(result=result, revision=project.revision)

    return app


def _answering(port: int) -> bool:
    """Whether a Graphimo server already answers on this local port."""
    import json
    from urllib.request import urlopen
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/bootstrap", timeout=2) as reply:
            return "token" in json.load(reply)
    except (OSError, ValueError):
        return False


def _detach(port: int) -> int:
    """Start this same command in the background and return once it answers."""
    import subprocess
    import sys
    import tempfile
    import time
    url = f"http://127.0.0.1:{port}"
    if _answering(port):
        print(f"Graphimo is already running at {url}")
        return 0
    argv = [a for a in sys.argv[1:] if a != "--detach"]
    if "--no-browser" not in argv:
        argv.append("--no-browser")
    log = Path(tempfile.gettempdir()) / f"graphimo-{port}.log"
    options = dict(start_new_session=True) if sys.platform != "win32" else dict(
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    with open(log, "ab") as out:
        proc = subprocess.Popen([sys.executable, "-m", "graphimo_core", *argv], stdin=subprocess.DEVNULL,
                                stdout=out, stderr=out, **options)
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            print(f"Graphimo stopped while starting. See {log}", file=sys.stderr)
            return 1
        if _answering(port):
            print(f"Graphimo is running at {url} (log: {log})")
            return 0
        time.sleep(.25)
    print(f"Graphimo did not answer on port {port} in time. See {log}", file=sys.stderr)
    return 1


def main():
    parser = argparse.ArgumentParser(description="Graphimo")
    parser.add_argument("project", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--dev", action="store_true", help="Read individual canvas assets directly from disk during development")
    parser.add_argument("--addon-dir", type=Path, action="append", default=[], help="Trusted local addon directory")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--detach", action="store_true", help="Run in the background, wait until the server answers, print its URL and exit")
    parser.add_argument("--create", action="store_true", help="Create the project folder when it does not exist")
    parser.add_argument("--no-addons", action="store_true", help="Disable all addons for this server")
    parser.add_argument("--disable-addon", action="append", default=[], metavar="ID")
    parser.add_argument("--snapshot-mib", type=int, default=64)
    args = parser.parse_args()
    if not 0 <= args.snapshot_mib <= 4096:
        parser.error("snapshot-mib must be between 0 and 4096")
    import os
    args.project = args.project.expanduser()
    if args.create:
        args.project.mkdir(parents=True, exist_ok=True)
    if args.detach:
        raise SystemExit(_detach(args.port))
    if args.dev:
        os.environ["GRAPHIMO_DEV"] = "1"
    if args.addon_dir:
        os.environ["GRAPHIMO_ADDON_PATH"] = os.pathsep.join(str(p.resolve(strict=True)) for p in args.addon_dir)
    if args.no_addons:
        os.environ['GRAPHIMO_DISABLE_ADDONS'] = '1'
    if args.disable_addon:
        os.environ['GRAPHIMO_DISABLED'] = ','.join([os.getenv('GRAPHIMO_DISABLED', ''), *args.disable_addon])
    limit = args.snapshot_mib * 1024 * 1024
    if args.project.is_dir():
        from .canvases import Canvases
        app = Canvases(args.project, limit).serve()
    else:
        app = create_app(Project(args.project, limit))
    url = f"http://127.0.0.1:{args.port}"
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=args.port)
