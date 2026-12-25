"""Run the Graphimo server and its kernel inside one Pyodide web worker.

There is no socket, subprocess or thread in a browser: requests reach the ASGI
application directly, code runs in an in-process IPython shell and a graph run
starts after the request that asked for it has been answered.
"""

from __future__ import annotations

import os
import shutil
import sys
import threading
import types
from pathlib import Path

DISABLED = "dvc,monitor,pytorch,colab,kaggle,deepnote,gdrive,onedrive,remote"

_pending: list[tuple] = []
_app = None
_root = Path()


class _DeferredThread:
    def __init__(self, target, args=(), daemon=True):
        self._job = (target, args)
        self._done = False

    def start(self):
        _pending.append((self, *self._job))

    def is_alive(self):
        return not self._done

    def join(self, timeout=None):
        pass


class _Alive:
    def is_alive(self):
        return True


def _install_kernel():
    """Swap the Jupyter transport of ``Kernel`` for an in-process shell."""
    # graphimo_core.kernel imports the Jupyter client, which a browser cannot run.
    sys.modules["jupyter_client"] = types.SimpleNamespace(KernelManager=None)
    from IPython.core.interactiveshell import InteractiveShell

    from graphimo_core import kernel

    class Output:
        """Text is sent in one piece per stream, as a Jupyter kernel does."""

        def __init__(self, emit):
            self.emit, self.name, self.parts = emit, "stdout", []

        def write(self, name, text):
            if name != self.name:
                self.flush()
                self.name = name
            self.parts.append(text)

        def flush(self):
            if text := "".join(self.parts):
                self.parts.clear()
                self.emit("stream", {"name": self.name, "text": text})

    class Stream:
        def __init__(self, name, output):
            self.name, self.output = name, output

        def write(self, text):
            self.output.write(self.name, text)
            return len(text)

        def flush(self):
            self.output.flush()

        def isatty(self):
            return False

    def start(self):
        if self.client:
            return
        InteractiveShell.clear_instance()
        shell = InteractiveShell.instance(user_ns={})
        shell.ast_node_interactivity = "none"
        self.shell, self.client, self.manager = shell, True, _Alive()
        sys.path.insert(0, str(self.cwd))
        if "matplotlib" in sys.modules or _importable("matplotlib"):
            # No GUI loop to hook: figures are only rendered inline.
            shell.enable_gui = lambda *args, **kwargs: None
            shell.enable_matplotlib("inline")
        self.execute(
            "from graphimo_core.kernel_support import run_call as __g_run, "
            "restore as __g_restore\n__g_ns = {}\n__g_results = {}"
        )

    def execute(self, code, callback=None, timeout=None):
        if not self.client:
            self.start()
        events, errors = [], []

        def emit(kind, content):
            event = {"kind": kind, "content": content, "buffers": []}
            events.append(event)
            if callback:
                callback(event)

        def publish(data, metadata=None, *, transient=None, update=False, **_):
            output.flush()
            kind = "update_display_data" if update else "display_data"
            emit(kind, {"data": data, "metadata": metadata or {},
                        "transient": transient or {}})

        def traceback(etype, evalue, stb):
            output.flush()
            errors.append(f"{etype.__name__}: {evalue}")
            emit("error", {"ename": etype.__name__, "evalue": str(evalue),
                           "traceback": stb})

        output = Output(emit)
        shell = self.shell
        # get_ipython() must answer with the shell of this canvas.
        InteractiveShell._instance = shell
        shell.display_pub.publish = publish
        shell._showtraceback = traceback
        previous = sys.stdout, sys.stderr, os.getcwd()
        sys.stdout, sys.stderr = Stream("stdout", output), Stream("stderr", output)
        os.chdir(self.cwd)
        try:
            shell.run_cell(code, store_history=False)
        finally:
            output.flush()
            sys.stdout, sys.stderr = previous[0], previous[1]
            os.chdir(previous[2])
        if errors:
            raise kernel.KernelError(errors[0])
        return events

    def execute_batch(self, jobs, timeout=None):
        outcomes = {}
        for ident, code, callback in jobs:
            try:
                self.execute(code, callback)
                outcomes[ident] = None
            except Exception as error:
                outcomes[ident] = str(error)
        return outcomes

    def close(self):
        if not self.client:
            return
        self.client = self.manager = None
        root = str(self.cwd) + os.sep
        for name, module in list(sys.modules.items()):
            if str(getattr(module, "__file__", "") or "").startswith(root):
                del sys.modules[name]
        if str(self.cwd) in sys.path:
            sys.path.remove(str(self.cwd))

    def widget_message(self, ident, data, callback, buffers=()):
        raise kernel.KernelError("Live widgets need the installed application")

    kernel.Kernel.start = start
    kernel.Kernel.execute = execute
    kernel.Kernel.execute_batch = execute_batch
    kernel.Kernel.close = close
    kernel.Kernel.kill = close
    kernel.Kernel.interrupt = lambda self: None
    kernel.Kernel.drain = lambda self, callback, limit=100: None
    kernel.Kernel.resources = lambda self: None
    kernel.Kernel.widget_message = widget_message


def _no_file_locks():
    """One worker owns the files. The browser only offers lock files, which
    block a second holder and would survive a closed tab."""
    import contextlib

    import filelock

    class Unlocked(contextlib.nullcontext):
        def __init__(self, *_, **__):
            super().__init__()

    filelock.FileLock = Unlocked


def _importable(name):
    import importlib.util

    return importlib.util.find_spec(name) is not None


def _run_inline():
    """There are no worker threads: call synchronous handlers directly."""
    import anyio.to_thread

    async def run_sync(func, *args, **_):
        return func(*args)

    anyio.to_thread.run_sync = run_sync


def boot(workspace: str) -> None:
    """Build the application for a workspace folder."""
    global _app, _root
    os.environ["GRAPHIMO_DISABLED"] = DISABLED
    _run_inline()
    _no_file_locks()
    _install_kernel()
    os.link = shutil.copy2

    from graphimo_core import project
    from graphimo_core.canvases import Canvases

    deferred = types.SimpleNamespace(
        Thread=_DeferredThread, RLock=threading.RLock, Lock=threading.Lock
    )
    project.threading = deferred
    _root = Path(workspace)
    _app = Canvases(_root, 16 * 1024 * 1024).serve()


async def request(method: str, url: str, headers: dict, body: bytes):
    """Answer one HTTP request as ``[status, headers, body]``."""
    path, _, query = url.partition("?")
    from urllib.parse import unquote

    headers = {**headers, "host": "localhost", "content-length": str(len(body))}
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": unquote(path),
        "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
        "headers": [(k.lower().encode(), str(v).encode()) for k, v in headers.items()],
        "client": ("127.0.0.1", 0), "server": ("localhost", 80),
    }
    status, sent_headers, chunks, delivered = 500, {}, [], False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
            sent_headers.update(
                (k.decode(), v.decode()) for k, v in message.get("headers", [])
            )
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await _app(scope, receive, send)
    return [status, sent_headers, b"".join(chunks)]


def pending_sources() -> str:
    """The Python of the canvases about to run, so their packages can be fetched."""
    if not _pending:
        return ""
    return "\n".join(
        path.read_text(encoding="utf-8", errors="ignore")
        for path in _root.rglob("*.py")
        if ".graphimo" not in path.parts
    )


def run_pending() -> bool:
    """Run the graphs queued by earlier requests."""
    ran = bool(_pending)
    while _pending:
        thread, target, args = _pending.pop(0)
        try:
            target(*args)
        finally:
            thread._done = True
    return ran
