"""Run the canvas on a Google Colab runtime with Google's ``colab`` CLI.

Install it with ``uv tool install google-colab-cli`` and sign in once from a
terminal (for example ``colab sessions``). Graphimo stores no credential: the
CLI keeps them. Set ``GRAPHIMO_COLAB_AUTH=adc`` to use gcloud's default
credentials instead of the CLI's browser sign-in.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from zipfile import ZipFile

from ..remote import safe_extract

id = "colab"
action = "Google Colab"
web_dir = Path(__file__).parent / "colab" / "web"

# Where the runtime keeps files. The CLI names the same folder without the slash.
_REMOTE = "/content"

# Runs inside the Colab kernel: unpack, run the program as __main__, then zip
# whatever it created or changed, even when it failed.
_RUNNER = """
import os, runpy, sys, zipfile
base = {base!r}
work = os.path.join(base, 'graphimo_job_{ident}')
os.makedirs(work, exist_ok=True)
with zipfile.ZipFile(os.path.join(base, 'graphimo_{ident}.zip')) as bundle:
    bundle.extractall(work)
def snapshot():
    seen = {{}}
    for folder, dirs, files in os.walk(work):
        dirs[:] = [d for d in dirs if d != '__pycache__' and not d.startswith('.')]
        for name in files:
            path = os.path.join(folder, name)
            stat = os.stat(path)
            seen[os.path.relpath(path, work)] = (stat.st_size, stat.st_mtime_ns)
    return seen
before = snapshot()
os.chdir(work)
sys.path.insert(0, work)
os.environ.setdefault('MPLBACKEND', 'Agg')
try:
    runpy.run_path({entry!r}, run_name='__main__')
finally:
    with zipfile.ZipFile(os.path.join(base, 'graphimo_{ident}_outputs.zip'), 'w') as out:
        for name, stamp in snapshot().items():
            if before.get(name) != stamp:
                out.write(os.path.join(work, name), name)
"""


class ColabCompute:
    title = "Google Colab"
    options = [
        {"name": "gpu", "label": "Accelerator", "choices": ["", "T4", "L4", "G4", "A100", "H100"], "default": ""},
        {"name": "packages", "label": "Extra pip packages", "default": ""},
    ]

    def status(self) -> dict:
        # Cheap on purpose: asking the CLI could open a sign-in prompt.
        if shutil.which("colab"):
            return {"ready": True, "detail": "Uses the account signed in to the colab CLI."}
        return {"ready": False, "detail": "Install the CLI: uv tool install google-colab-cli"}

    def run(self, job) -> None:
        gpu = job.options.get("gpu") or ""
        if gpu not in self.options[0]["choices"]:
            raise ValueError(f"Unknown accelerator: {gpu}")
        packages = str(job.options.get("packages") or "").split()
        if any(name.startswith("-") for name in packages):
            raise ValueError("Give package names only, without pip options")

        auth = os.getenv("GRAPHIMO_COLAB_AUTH")
        colab = [shutil.which("colab") or "colab", *(["--auth", auth] if auth else [])]
        session = f"graphimo-{job.id}"
        archive = f"graphimo_{job.id}.zip"
        produced = f"graphimo_{job.id}_outputs.zip"

        def call(*args, **kwargs) -> None:
            code = job.command([*colab, *args], **kwargs)
            if code:
                raise RuntimeError(f"colab {args[0]} failed with exit code {code}. See the log.")

        job.log(f"Starting a Colab {gpu or 'CPU'} runtime ({session})")
        started = False
        try:
            # Set before the call: a cancel during allocation must still stop it.
            started = True
            call("new", "-s", session, *(["--gpu", gpu] if gpu else []), timeout=600)
            call("upload", "-s", session, str(job.bundle), f"{_REMOTE.lstrip('/')}/{archive}", timeout=1800)
            with ZipFile(job.bundle) as bundle:
                if "requirements.txt" in bundle.namelist():
                    requirements = job.folder / "requirements.txt"
                    requirements.write_bytes(bundle.read("requirements.txt"))
                    call("install", "-s", session, "-r", str(requirements), timeout=1800)
            if packages:
                call("install", "-s", session, *packages, timeout=1800)
            runner = job.folder / "runner.py"
            runner.write_text(_RUNNER.format(base=_REMOTE, ident=job.id, entry=job.entry), encoding="utf-8")
            job.log(f"Running {job.entry}")
            code = job.command([*colab, "exec", "-s", session, "-f", str(runner), "--timeout", "0"])
            # Fetch what exists before reporting a failure.
            local = job.folder / "outputs.zip"
            fetched = job.command([*colab, "download", "-s", session,
                                   f"{_REMOTE.lstrip('/')}/{produced}", str(local)], timeout=1800)
            if fetched == 0 and local.is_file():
                for name in safe_extract(local, job.outputs):
                    job.log(f"output: {name}")
                local.unlink()
            if code:
                raise RuntimeError(f"The program failed on Colab (exit code {code}). See the log.")
            if fetched:
                raise RuntimeError("The program ran, but its outputs could not be downloaded.")
        finally:
            if started:
                job.log("Stopping the runtime")
                if job.command([*colab, "stop", "-s", session], timeout=120, cancellable=False):
                    job.log(f"warning: check for a session left running: colab stop -s {session}")


compute = ColabCompute()
