"""Remote storage and remote compute contributed by addons.

An addon opts in with a ``storage`` and/or a ``compute`` object.

Storage (OneDrive, Google Drive, S3, a synced folder...)::

    storage.title            # shown to the person
    storage.status()         # {"ready": bool, "detail": str}; must not block or prompt
    storage.list()           # names of stored archives
    storage.put(path, name)  # upload a local file
    storage.get(name, path)  # download to a local path

Compute (Google Colab, Kaggle, a cluster...)::

    compute.title
    compute.options          # [{"name", "label", "choices"?, "default"?}]
    compute.status()         # as above
    compute.run(job)         # run job.entry from job.bundle, fill job.outputs

``run`` executes on its own thread. It reports progress with ``job.log``, runs
local tools with ``job.command`` so that cancelling works, and raises on failure.
Credentials stay with the provider; Graphimo never stores them.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .project import atomic_text
from .python_export import python_project_archive
from .source import GraphError

_MAX_BUNDLE = 512 * 1024 * 1024
_MAX_UNPACKED = 2 * 1024 * 1024 * 1024
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,120}\.zip")
# Jobs whose thread lives in this process, shared by every canvas of a collection.
_LIVE: dict[str, "Job"] = {}


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, ident: str, folder: Path, entry: str, options: dict):
        self.id = ident
        self.folder = folder
        self.entry = entry
        self.options = options
        self.bundle = folder / "bundle.zip"
        self.outputs = folder / "outputs"
        self.cancelled = threading.Event()
        self.thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def log(self, line: str) -> None:
        with self._lock, (self.folder / "log.txt").open("a", encoding="utf-8") as stream:
            stream.write(line.rstrip("\n") + "\n")

    def command(self, argv: list[str], *, timeout: float | None = None, cancellable: bool = True) -> int:
        """Run a local tool, stream it to the job log and return its exit code.

        Pass ``cancellable=False`` for cleanup that must happen after a cancel.
        """
        if cancellable and self.cancelled.is_set():
            raise Cancelled
        process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace",
        )
        reader = threading.Thread(target=lambda: [self.log(line) for line in process.stdout], daemon=True)
        reader.start()
        deadline = None if timeout is None else time.monotonic() + timeout
        try:
            while process.poll() is None:
                if cancellable and self.cancelled.is_set():
                    raise Cancelled
                if deadline is not None and time.monotonic() > deadline:
                    raise GraphError(f"{argv[0]} did not finish within {timeout:.0f} s")
                time.sleep(0.1)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
            reader.join(timeout=5)
        return process.returncode


def safe_extract(archive: Path, destination: Path) -> list[str]:
    """Unpack a ZIP that came from elsewhere without leaving ``destination``."""
    with ZipFile(archive) as bundle:
        infos = bundle.infolist()
        if sum(info.file_size for info in infos) > _MAX_UNPACKED:
            raise GraphError("Archive is too large to unpack")
        for info in infos:
            name = info.filename
            parts = Path(name).parts
            if name.startswith(("/", "\\")) or "\\" in name or ".." in parts or (parts and ":" in parts[0]):
                raise GraphError(f"Unsafe path in archive: {name}")
        bundle.extractall(destination)
        return [info.filename for info in infos if not info.is_dir()]


# Sent to a remote machine: unpack the bundle, run the program as __main__, then
# zip whatever it created or changed, even when it failed.
_RUNNER = """
import os, runpy, sys, zipfile
def graphimo_run(archive, work, entry, outputs):
    os.makedirs(work, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(work)
    def snapshot():
        seen = {}
        for folder, dirs, files in os.walk(work):
            dirs[:] = [d for d in dirs if d != '__pycache__' and not d.startswith('.')]
            for name in files:
                path = os.path.join(folder, name)
                stat = os.stat(path)
                seen[os.path.relpath(path, work)] = (stat.st_size, stat.st_mtime_ns)
        return seen
    before = snapshot()
    previous = os.getcwd()
    os.chdir(work)
    sys.path.insert(0, work)
    os.environ.setdefault('MPLBACKEND', 'Agg')
    try:
        runpy.run_path(entry, run_name='__main__')
    finally:
        os.chdir(previous)
        with zipfile.ZipFile(outputs, 'w') as out:
            for name, stamp in snapshot().items():
                if before.get(name) != stamp:
                    out.write(os.path.join(work, name), name)
"""


def runner_source(archive: str, work: str, entry: str, outputs: str) -> str:
    """Python to run on the remote side. Every argument is a path there."""
    return f"{_RUNNER}\ngraphimo_run({archive!r}, {work!r}, {entry!r}, {outputs!r})\n"


def package_names(value) -> list[str]:
    names = str(value or "").split()
    if any(name.startswith("-") for name in names):
        raise GraphError("Give package names only, without pip options")
    return names


class RemoteManager:
    def __init__(self, project, plugins: dict, *, restore_root: Path | None = None):
        self.project = project
        self.plugins = plugins
        self.dir = project.meta / "jobs"
        self.restore_root = restore_root or project.root / "restored"

    # Providers -------------------------------------------------------------

    def providers(self, kind: str) -> dict:
        return {name: provider for name, plugin in self.plugins.items()
                if (provider := getattr(plugin, kind, None)) is not None}

    def provider(self, kind: str, name: str):
        provider = self.providers(kind).get(name)
        if provider is None:
            raise GraphError(f"No {kind} provider named {name}")
        return provider

    def catalog(self) -> dict:
        result = {}
        for kind in ("storage", "compute"):
            result[kind] = []
            for name, provider in self.providers(kind).items():
                try:
                    status = provider.status()
                except Exception as exc:
                    status = {"ready": False, "detail": str(exc)}
                item = {"id": name, "title": getattr(provider, "title", name), **status}
                if kind == "compute":
                    item["options"] = getattr(provider, "options", [])
                result[kind].append(item)
        return result

    # Compute ---------------------------------------------------------------

    def _data_files(self, names: list[str]) -> list[tuple[Path, str]]:
        root = Path(self.project.root).resolve()
        files = []
        for name in names:
            if not isinstance(name, str) or not name.strip():
                raise GraphError("Data files must be relative paths")
            path = (root / name).resolve()
            if not path.is_relative_to(root) or not path.exists():
                raise GraphError(f"Not found in the workspace: {name}")
            for item in sorted(path.rglob("*")) if path.is_dir() else [path]:
                relative = item.relative_to(root)
                if item.is_file() and not item.is_symlink() and not any(p.startswith(".") for p in relative.parts):
                    files.append((item, relative.as_posix()))
        if sum(path.stat().st_size for path, _ in files) > _MAX_BUNDLE:
            raise GraphError("Data files exceed 512 MiB")
        return files

    def _bundle(self, destination: Path, names: list[str]) -> None:
        """The portable Python export, plus the data files the person named."""
        with self.project.lock:
            self.project.check_disk()
            destination.write_bytes(python_project_archive(self.project))
        with ZipFile(destination, "a", ZIP_DEFLATED) as archive:
            present = set(archive.namelist())
            for path, relative in self._data_files(names):
                if relative not in present:
                    archive.write(path, relative)
            # Metrics logging and friends import graphimo_core on the remote side.
            for source in Path(__file__).parent.glob("*.py"):
                if (name := f"graphimo_core/{source.name}") not in present:
                    archive.write(source, name)

    def submit(self, name: str, options: dict | None = None, files: list[str] | None = None) -> dict:
        provider = self.provider("compute", name)
        status = provider.status()
        if not status.get("ready"):
            raise GraphError(status.get("detail") or "This provider is not ready")
        ident = uuid.uuid4().hex[:12]
        folder = self.dir / ident
        folder.mkdir(parents=True)
        job = Job(ident, folder, self.project.path.relative_to(self.project.root).as_posix(), dict(options or {}))
        try:
            self._bundle(job.bundle, list(files or []))
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        record = {"id": ident, "provider": name, "options": job.options, "status": "running",
                  "started": time.time(), "finished": None, "error": None}
        self._save(job.folder, record)
        _LIVE[ident] = job
        job.thread = threading.Thread(target=self._run, args=(provider, job, record), daemon=True)
        job.thread.start()
        return record

    def _run(self, provider, job: Job, record: dict) -> None:
        try:
            job.outputs.mkdir(exist_ok=True)
            provider.run(job)
            record["status"] = "cancelled" if job.cancelled.is_set() else "completed"
        except Cancelled:
            record["status"] = "cancelled"
        except Exception as exc:
            record.update(status="cancelled" if job.cancelled.is_set() else "failed", error=str(exc))
            job.log(f"error: {exc}")
        finally:
            record["finished"] = time.time()
            self._save(job.folder, record)
            _LIVE.pop(job.id, None)

    def _save(self, folder: Path, record: dict) -> None:
        atomic_text(folder / "job.json", json.dumps(record, indent=2, allow_nan=False))

    def _record(self, folder: Path) -> dict:
        record = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        if record["status"] == "running" and record["id"] not in _LIVE:
            record.update(status="interrupted", finished=time.time(),
                          error="Graphimo stopped during this job. Check the provider for a session left running.")
            self._save(folder, record)
        return record

    def jobs(self) -> list[dict]:
        records = []
        for path in self.dir.glob("*/job.json") if self.dir.is_dir() else []:
            try:
                records.append(self._record(path.parent))
            except (OSError, ValueError, KeyError):
                continue
        return sorted(records, key=lambda r: r["started"], reverse=True)

    def _folder(self, ident: str) -> Path:
        if not isinstance(ident, str) or not re.fullmatch("[a-f0-9]{12}", ident):
            raise GraphError("Invalid job id")
        folder = self.dir / ident
        if not (folder / "job.json").is_file():
            raise GraphError("Unknown job")
        return folder

    def job(self, ident: str, *, tail: int = 200) -> dict:
        folder = self._folder(ident)
        record = self._record(folder)
        log = folder / "log.txt"
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.is_file() else []
        outputs = folder / "outputs"
        record["log"] = lines[-tail:]
        record["outputs"] = sorted(p.relative_to(outputs).as_posix() for p in outputs.rglob("*") if p.is_file())
        record["outputs_folder"] = str(outputs)
        return record

    def cancel(self, ident: str) -> dict:
        self._folder(ident)
        if job := _LIVE.get(ident):
            job.cancelled.set()
        return {"id": ident}

    def close(self) -> None:
        """Give providers a chance to release remote machines before the server exits."""
        mine = [job for job in list(_LIVE.values()) if job.folder.parent == self.dir]
        for job in mine:
            job.cancelled.set()
        for job in mine:
            if job.thread:
                job.thread.join(timeout=60)

    # Storage ---------------------------------------------------------------

    def _archive_name(self, name: str) -> str:
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise GraphError("Use a plain archive name ending in .zip")
        return name

    def push(self, provider_name: str, name: str | None = None) -> dict:
        """Upload sources, experiments and saved results as one archive."""
        provider = self.provider("storage", provider_name)
        stem = re.sub(r"[^A-Za-z0-9._ -]", "-", self.project.root.name).strip("-. ") or "graphimo"
        name = self._archive_name(name or f"{stem[:80]}-{time.strftime('%Y%m%d-%H%M%S')}.zip")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / name
            with self.project.lock, self.project.writer:
                self.project.check_idle()
                self.project.check_disk()
                path.write_bytes(python_project_archive(self.project))
                meta = self.project.meta
                with ZipFile(path, "a", ZIP_DEFLATED) as archive:
                    for item in sorted(meta.rglob("*")):
                        relative = item.relative_to(meta)
                        if (item.is_file() and not item.is_symlink() and relative.parts[0] != "jobs"
                                and item.suffix != ".lock"):
                            archive.write(item, (Path(".graphimo") / meta.name / relative).as_posix())
            provider.put(path, name)
        return {"name": name}

    def stored(self, provider_name: str) -> list[str]:
        return sorted(n for n in self.provider("storage", provider_name).list() if _NAME.fullmatch(n))

    def pull(self, provider_name: str, name: str) -> dict:
        """Restore an archive into a new folder. Never writes over existing work."""
        provider = self.provider("storage", provider_name)
        name = self._archive_name(name)
        destination = self.restore_root / name[:-4]
        if destination.exists():
            raise GraphError(f"{destination} already exists")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / name
            provider.get(name, path)
            self.restore_root.mkdir(parents=True, exist_ok=True)
            staging = Path(tempfile.mkdtemp(prefix=".restore-", dir=self.restore_root))
            try:
                safe_extract(path, staging)
                staging.rename(destination)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
        return {"folder": str(destination)}


def register_routes(app, manager: RemoteManager) -> None:
    @app.get("/api/remote")
    def remote():
        return {**manager.catalog(), "jobs": manager.jobs()[:50]}

    @app.post("/api/remote/run")
    def remote_run(data: dict):
        return manager.submit(data["provider"], data.get("options"), data.get("files"))

    @app.get("/api/remote/job/{ident}")
    def remote_job(ident: str):
        return manager.job(ident)

    @app.post("/api/remote/cancel")
    def remote_cancel(data: dict):
        return manager.cancel(data["id"])

    @app.post("/api/remote/push")
    def remote_push(data: dict):
        return manager.push(data["provider"], data.get("name"))

    @app.get("/api/remote/files/{provider}")
    def remote_files(provider: str):
        return {"names": manager.stored(provider)}

    @app.post("/api/remote/pull")
    def remote_pull(data: dict):
        return manager.pull(data["provider"], data["name"])
