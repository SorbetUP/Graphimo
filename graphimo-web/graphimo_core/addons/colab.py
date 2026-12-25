"""Run the canvas on a Google Colab runtime with Google's ``colab`` CLI.

Install it with ``uv tool install google-colab-cli`` and sign in once from a
terminal (for example ``colab sessions``). Graphimo stores no credential: the
CLI keeps them. Set ``GRAPHIMO_COLAB_AUTH=adc`` to use gcloud's default
credentials instead of the CLI's browser sign-in.
"""

from __future__ import annotations

import os
import shutil
from zipfile import ZipFile

from ..remote import package_names, runner_source, safe_extract

id = "colab"

# Where the runtime keeps files. The CLI names the same folder without the slash.
_REMOTE = "/content"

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
        packages = package_names(job.options.get("packages"))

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
            runner.write_text(runner_source(
                f"{_REMOTE}/{archive}", f"{_REMOTE}/graphimo_job_{job.id}", job.entry, f"{_REMOTE}/{produced}",
            ), encoding="utf-8")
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
