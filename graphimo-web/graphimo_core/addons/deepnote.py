"""Run the canvas in a Deepnote session (experimental).

Needs a Team or Enterprise plan, an API key in ``DEEPNOTE_TOKEN`` and the id of
an existing, preferably empty, notebook: Deepnote runs code only inside a
session of one. The session works on a private copy of it.
"""

from __future__ import annotations

import base64
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ..remote import Cancelled, package_names, runner_source, safe_extract

id = "deepnote"

_API = "https://api.deepnote.com/v2"
_CHUNK = 256 * 1024
_POLL = 5.0


class DeepnoteCompute:
    title = "Deepnote (experimental)"
    options = [
        {"name": "notebook", "label": "Notebook id (an empty notebook)", "default": ""},
        {"name": "packages", "label": "Extra pip packages", "default": ""},
    ]

    def status(self) -> dict:
        if os.getenv("DEEPNOTE_TOKEN"):
            return {"ready": True, "detail": "Uses DEEPNOTE_TOKEN. Needs a Team or Enterprise plan."}
        return {"ready": False, "detail": "Start Graphimo with DEEPNOTE_TOKEN set (Team or Enterprise plan)."}

    def _call(self, method: str, path: str, data: dict | None = None) -> dict:
        request = Request(
            _API + path, method=method,
            data=None if data is None else json.dumps(data).encode(),
            headers={"Authorization": f"Bearer {os.environ['DEEPNOTE_TOKEN']}",
                     "Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urlopen(request, timeout=150) as response:
                raw = response.read()
        except HTTPError as error:
            detail = error.read().decode(errors="replace")[:300]
            raise _ApiError(error.code, f"Deepnote answered {error.code}: {detail}") from None
        return json.loads(raw) if raw else {}

    def run(self, job) -> None:
        notebook = str(job.options.get("notebook") or "").strip()
        if not notebook:
            raise ValueError("Give the id of a notebook for Deepnote to run in")
        packages = package_names(job.options.get("packages"))
        session = self._call("POST", "/sessions", {"notebookId": notebook})["session"]
        ident = session.get("id") or session["sessionId"]
        try:
            self._in_session(job, ident, notebook, packages)
        finally:
            job.log("Stopping the Deepnote session")
            try:
                self._call("DELETE", f"/sessions/{ident}")
            except Exception as error:
                job.log(f"warning: stop the session in Deepnote: {error}")

    def _execute(self, job, session: str, notebook: str, code: str) -> str:
        """Run a short snippet in the session and return what it printed."""
        while True:
            if job.cancelled.is_set():
                raise Cancelled
            try:
                reply = self._call("POST", f"/sessions/{session}/execute",
                                   {"notebookId": notebook, "code": code, "timeoutMs": 120000})
                break
            except _ApiError as error:
                # Busy: the session first runs the notebook itself.
                if error.code != 409 or job.cancelled.wait(_POLL):
                    raise
        printed = []
        for output in reply.get("outputs", []):
            if output.get("output_type") == "error":
                raise RuntimeError(f"{output.get('ename')}: {output.get('evalue')}")
            if output.get("output_type") == "stream":
                text = output.get("text", "")
                printed.append(text if isinstance(text, str) else "".join(text))
        return "".join(printed)

    def _in_session(self, job, session: str, notebook: str, packages: list[str]) -> None:
        def execute(code: str) -> str:
            return self._execute(job, session, notebook, code)

        work = f"/tmp/graphimo_{job.id}"
        execute(f"import os\nos.makedirs({work!r}, exist_ok=True)\nopen({work + '/bundle.b64'!r}, 'w').close()")
        payload = base64.b64encode(job.bundle.read_bytes()).decode()
        for start in range(0, len(payload), _CHUNK):
            execute(f"open({work + '/bundle.b64'!r}, 'a').write({payload[start:start + _CHUNK]!r}) and None")
        runner = runner_source(f"{work}/bundle.zip", f"{work}/job", job.entry, f"{work}/outputs.zip")
        install = f"subprocess.check_call([sys.executable, '-m', 'pip', 'install', *{packages!r}])\n" if packages else ""
        script = f"import base64, subprocess, sys\n{install}" \
                 f"open({work + '/bundle.zip'!r}, 'wb').write(base64.b64decode(open({work + '/bundle.b64'!r}).read()))\n" \
                 + runner
        # A call lasts two minutes at most, so the program runs beside the kernel.
        execute(
            "import subprocess, sys\n"
            f"open({work + '/run.py'!r}, 'w').write({script!r})\n"
            f"_graphimo = subprocess.Popen([sys.executable, {work + '/run.py'!r}], "
            f"stdout=open({work + '/log.txt'!r}, 'w'), stderr=subprocess.STDOUT)"
        )
        job.log(f"Running {job.entry}")
        read = 0
        while True:
            state = execute(
                "print(_graphimo.poll())\n"
                f"print(open({work + '/log.txt'!r}, errors='replace').read()[{read}:], end='')"
            )
            code, _, text = state.partition("\n")
            read += len(text)
            for line in text.splitlines():
                job.log(line)
            if code != "None":
                break
            if job.cancelled.wait(_POLL):
                raise Cancelled
        encoded = execute(
            "import base64, os\n"
            f"p = {work + '/outputs.zip'!r}\n"
            "print(base64.b64encode(open(p, 'rb').read()).decode() if os.path.exists(p) else '', end='')"
        ).strip()
        if encoded:
            local = job.folder / "outputs.zip"
            local.write_bytes(base64.b64decode(encoded))
            for name in safe_extract(local, job.outputs):
                job.log(f"output: {name}")
            local.unlink()
        if code != "0":
            raise RuntimeError(f"The program failed on Deepnote (exit code {code}). See the log.")


class _ApiError(RuntimeError):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


compute = DeepnoteCompute()
