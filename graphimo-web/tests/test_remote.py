"""Remote providers: storage through a folder, Colab through a stand-in CLI."""
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from graphimo_core.addons import colab
from graphimo_core.project import Project
from graphimo_core.remote import RemoteManager, safe_extract
from graphimo_core.server import create_app
from graphimo_core.source import GraphError

PROGRAM = """# graphimo:node
def double(value: int = 21):
    from pathlib import Path
    from graphimo_core.controls import __name__ as _controls
    data = Path('data/input.txt').read_text()
    Path('result.txt').write_text(f'{value * 2} {data}')
    print('finished remotely')
    return value * 2


if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 1a2b3c4d
    g_double_1a2b3c4d = double()
    pass
    # graphimo:end
"""

# Implements the five subcommands the addon uses, against a local directory.
FAKE_CLI = """#!{python}
import os, shutil, subprocess, sys, time
from pathlib import Path
root = Path(os.environ['FAKE_COLAB'])
args = sys.argv[1:]
with (root / 'calls.log').open('a') as log:
    log.write(' '.join(args) + '\\n')
if args[0] == 'upload':
    shutil.copy(args[-2], root / args[-1])
elif args[0] == 'download':
    shutil.copy(root / args[-2], args[-1])
elif args[0] == 'exec':
    if os.environ.get('FAKE_COLAB_HANG'):
        time.sleep(60)
    runner = Path(args[args.index('-f') + 1])
    local = runner.with_suffix('.local.py')
    local.write_text(runner.read_text().replace("'/content/", "'" + str(root / 'content') + "/"))
    sys.exit(subprocess.run([sys.executable, str(local)]).returncode)
"""


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "ws"
    (root / "data").mkdir(parents=True)
    (root / "data" / "input.txt").write_text("ok")
    (root / "main.py").write_text(PROGRAM)
    project = Project(root / "main.py", 1024**2)
    yield project
    project.close()


@pytest.fixture
def fake_colab(tmp_path, monkeypatch):
    remote = tmp_path / "vm"
    (remote / "content").mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cli = bin_dir / "colab"
    cli.write_text(FAKE_CLI.format(python=sys.executable))
    cli.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_COLAB", str(remote))
    monkeypatch.delenv("GRAPHIMO_COLAB_AUTH", raising=False)
    return remote


def wait_for(client, ident, headers):
    for _ in range(300):
        job = client.get(f"/api/remote/job/{ident}", headers=headers).json()
        if job["status"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_colab_job_runs_the_program_and_returns_its_outputs(workspace, fake_colab, tmp_path):
    app = create_app(workspace, token="t")
    headers = {"X-Graphimo-Token": "t"}
    with TestClient(app) as client:
        catalog = client.get("/api/remote", headers=headers).json()
        compute = {p["id"]: p for p in catalog["compute"]}
        assert compute.keys() == {"colab", "kaggle", "deepnote"} and compute["colab"]["ready"]
        assert {p["id"] for p in catalog["storage"]} == {"gdrive", "onedrive"}
        job = client.post("/api/remote/run", headers=headers,
                          json={"provider": "colab", "options": {"gpu": "T4"}, "files": ["data"]}).json()
        done = wait_for(client, job["id"], headers)
    assert done["status"] == "completed", done["log"]
    assert done["outputs"] == ["result.txt"]
    assert (Path(done["outputs_folder"]) / "result.txt").read_text() == "42 ok"
    assert "finished remotely" in "\n".join(done["log"])
    calls = (fake_colab / "calls.log").read_text().splitlines()
    assert [c.split()[0] for c in calls] == ["new", "upload", "exec", "download", "stop"]
    assert calls[0] == f"new -s graphimo-{job['id']} --gpu T4"
    assert calls[2].endswith("--timeout 0")


def test_colab_failure_still_returns_outputs_and_stops_the_runtime(workspace, fake_colab):
    (workspace.root / "data" / "input.txt").unlink()
    program = workspace.path.read_text().replace(
        "data = Path('data/input.txt').read_text()", "Path('partial.txt').write_text('x'); raise SystemExit(3)")
    workspace.path.write_text(program)
    workspace.reload()
    manager = RemoteManager(workspace, {"colab": colab})
    job = manager.submit("colab")
    for _ in range(300):
        done = manager.job(job["id"])
        if done["status"] != "running":
            break
        time.sleep(0.1)
    assert done["status"] == "failed" and "exit code 3" in done["error"]
    assert done["outputs"] == ["partial.txt"]
    assert (fake_colab / "calls.log").read_text().splitlines()[-1].startswith("stop ")


def test_cancel_stops_the_runtime(workspace, fake_colab, monkeypatch):
    monkeypatch.setenv("FAKE_COLAB_HANG", "1")
    manager = RemoteManager(workspace, {"colab": colab})
    job = manager.submit("colab", files=["data"])
    calls = fake_colab / "calls.log"
    for _ in range(300):
        if calls.exists() and "exec" in calls.read_text():
            break
        time.sleep(0.1)
    manager.close()
    assert manager.job(job["id"])["status"] == "cancelled"
    assert calls.read_text().splitlines()[-1].startswith("stop ")


def test_colab_rejects_bad_requests(workspace, monkeypatch):
    manager = RemoteManager(workspace, {"colab": colab})
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(GraphError, match="uv tool install"):
        manager.submit("colab")
    monkeypatch.setattr(shutil, "which", lambda _name: "/bin/colab")
    for files in (["../outside"], ["missing.csv"]):
        with pytest.raises(GraphError, match="Not found"):
            manager.submit("colab", files=files)
    with pytest.raises(GraphError, match="No compute provider"):
        manager.submit("unknown")
    assert manager.jobs() == []


class FolderStorage:
    """A complete storage provider: what a Drive or OneDrive addon implements."""
    title = "Folder"

    def __init__(self, folder):
        self.folder = folder

    def status(self):
        return {"ready": True, "detail": str(self.folder)}

    def list(self):
        return [p.name for p in self.folder.iterdir()]

    def put(self, path, name):
        shutil.copy(path, self.folder / name)

    def get(self, name, path):
        shutil.copy(self.folder / name, path)


class FolderAddon:
    def __init__(self, folder):
        self.storage = FolderStorage(folder)


def test_storage_round_trip_keeps_experiments_and_never_overwrites(workspace, tmp_path):
    cloud = tmp_path / "cloud"
    cloud.mkdir()
    runs = workspace.meta / "runs"
    runs.mkdir(exist_ok=True)
    (runs / "abc.json").write_text('{"id": "abc"}')
    manager = RemoteManager(workspace, {"folder": FolderAddon(cloud)})
    name = manager.push("folder", "backup.zip")["name"]
    assert manager.stored("folder") == [name]
    restored = Path(manager.pull("folder", name)["folder"])
    assert (restored / "main.py").read_text() == workspace.path.read_text()
    assert (restored / ".graphimo" / "main" / "runs" / "abc.json").is_file()
    with pytest.raises(GraphError, match="already exists"):
        manager.pull("folder", name)
    with pytest.raises(GraphError, match="plain archive name"):
        manager.pull("folder", "../backup.zip")


def test_archives_cannot_write_outside_their_folder(tmp_path):
    bad = tmp_path / "bad.zip"
    with ZipFile(bad, "w") as archive:
        archive.writestr("../escape.txt", "x")
    with pytest.raises(GraphError, match="Unsafe path"):
        safe_extract(bad, tmp_path / "out")
    assert not (tmp_path / "escape.txt").exists()


def test_colab_dialog_runs_a_job_from_the_canvas(workspace, fake_colab, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    workspace.close()
    proc = subprocess.Popen(
        [sys.executable, "-m", "graphimo_core", str(workspace.path), "--port", str(port), "--no-browser"],
        cwd=Path(__file__).parents[1], env=dict(os.environ, HOME=str(tmp_path)),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(200):
            try:
                urlopen(f"http://127.0.0.1:{port}/api/bootstrap", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{port}/")
            page.locator("#more-btn").click()
            page.locator("#more-menu").get_by_role("button", name="Cloud & remote").click()
            page.get_by_label("Run on").select_option("colab")
            page.get_by_label("Data files or folders to send, comma separated").fill("data")
            page.get_by_role("button", name="Run this canvas remotely").click()
            log = page.get_by_label("Job log")
            sync_api.expect(log).to_contain_text("finished remotely", timeout=30000)
            sync_api.expect(log).to_contain_text("Outputs in", timeout=30000)
            sync_api.expect(page.get_by_role("button", name=re.compile("^completed"))).to_be_visible()
            assert errors == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=30)
