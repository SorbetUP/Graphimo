"""Run the canvas as a private Kaggle script kernel with the ``kaggle`` CLI.

Install it with ``uv tool install kaggle`` and create an API token in your Kaggle
account settings. The CLI reads the credential; Graphimo never does.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess

from ..remote import Cancelled, package_names, runner_source, safe_extract

id = "kaggle"

# A kernel push carries one source file, so the bundle travels inside it.
_MAX_BUNDLE = 700 * 1024
_POLL = 15.0


class KaggleCompute:
    title = "Kaggle"
    options = [
        {"name": "gpu", "label": "GPU", "choices": ["no", "yes"], "default": "no"},
        {"name": "internet", "label": "Internet access", "choices": ["no", "yes"], "default": "no"},
        {"name": "datasets", "label": "Datasets to mount (owner/name)", "default": ""},
        {"name": "packages", "label": "Extra pip packages (needs internet)", "default": ""},
    ]

    def status(self) -> dict:
        if shutil.which("kaggle"):
            return {"ready": True, "detail": "Uses the API token of the kaggle CLI."}
        return {"ready": False, "detail": "Install the CLI: uv tool install kaggle"}

    def _username(self) -> str:
        shown = subprocess.run(
            [shutil.which("kaggle") or "kaggle", "config", "view"], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=60,
        )
        match = re.search(r"^- username: (\S+)$", shown.stdout, re.MULTILINE)
        if not match or match[1] == "None":
            raise RuntimeError("The kaggle CLI is not signed in. Create an API token in your Kaggle settings.")
        return match[1]

    def run(self, job) -> None:
        packages = package_names(job.options.get("packages"))
        internet = job.options.get("internet") == "yes"
        if packages and not internet:
            raise ValueError("Installing packages needs internet access")
        datasets = str(job.options.get("datasets") or "").split()
        if job.bundle.stat().st_size > _MAX_BUNDLE:
            raise ValueError("The program and its data are too large to send. Put data in a Kaggle dataset.")
        kaggle = shutil.which("kaggle") or "kaggle"
        slug = f"graphimo-{job.id}"
        ident = f"{self._username()}/{slug}"

        folder = job.folder / "kernel"
        folder.mkdir()
        payload = base64.b64encode(job.bundle.read_bytes()).decode()
        install = (f"import subprocess, sys\nsubprocess.check_call([sys.executable, '-m', 'pip', 'install', "
                   f"*{packages!r}])\n" if packages else "")
        (folder / "run.py").write_text(
            "import base64, os\n" + install
            + "os.makedirs('/kaggle/tmp', exist_ok=True)\n"
            + f"open('/kaggle/tmp/graphimo.zip', 'wb').write(base64.b64decode('{payload}'))\n"
            + runner_source("/kaggle/tmp/graphimo.zip", "/kaggle/tmp/job", job.entry,
                            "/kaggle/working/graphimo_outputs.zip"),
            encoding="utf-8",
        )
        (folder / "kernel-metadata.json").write_text(json.dumps({
            "id": ident, "title": slug, "code_file": "run.py", "language": "python",
            "kernel_type": "script", "is_private": True, "enable_gpu": job.options.get("gpu") == "yes",
            "enable_internet": internet, "dataset_sources": datasets,
        }), encoding="utf-8")

        def call(*args, **kwargs) -> None:
            code = job.command([kaggle, *args], **kwargs)
            if code:
                raise RuntimeError(f"kaggle {args[1]} failed with exit code {code}. See the log.")

        job.log(f"Sending private kernel {ident}")
        call("kernels", "push", "-p", str(folder), timeout=600)
        try:
            state = self._wait(job, kaggle, ident)
        except Cancelled:
            # The CLI has no stop command: deleting the kernel we just made ends it.
            job.command([kaggle, "kernels", "delete", ident, "-y"], timeout=120, cancellable=False)
            raise
        fetched = job.folder / "kaggle-output"
        call("kernels", "output", ident, "-p", str(fetched), "-o", timeout=1800)
        archive = fetched / "graphimo_outputs.zip"
        if archive.is_file():
            for name in safe_extract(archive, job.outputs):
                job.log(f"output: {name}")
        if state != "complete":
            raise RuntimeError(f"The kernel ended with status {state}. See https://www.kaggle.com/code/{ident}")

    def _wait(self, job, kaggle: str, ident: str) -> str:
        last = None
        while True:
            shown = subprocess.run([kaggle, "kernels", "status", ident], stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, timeout=120)
            match = re.search(r'has status "([^"]+)"', shown.stdout)
            if shown.returncode or not match:
                raise RuntimeError(f"Cannot read the kernel status: {(shown.stdout + shown.stderr).strip()[-300:]}")
            state = match[1].rsplit(".", 1)[-1].lower()
            if state != last:
                job.log(f"status: {state}")
                last = state
            if state == "complete" or "error" in state or "cancel" in state:
                return state
            if job.cancelled.wait(_POLL):
                raise Cancelled


compute = KaggleCompute()
