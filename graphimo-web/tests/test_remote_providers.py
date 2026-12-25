# ruff: noqa: F811 - pytest fixture imported from test_remote
"""Kaggle and cloud drives through stand-in CLIs, Deepnote through a stand-in API."""
import contextlib
import io
import json
import os
import sys
import time
from pathlib import Path

import pytest

from graphimo_core.addons import deepnote, gdrive, kaggle, onedrive
from graphimo_core.remote import RemoteManager
from test_remote import PROGRAM, workspace  # noqa: F401  (fixture)

FAKE_KAGGLE = """#!{python}
import json, os, shutil, subprocess, sys
from pathlib import Path
root = Path(os.environ['FAKE_ROOT'])
args = sys.argv[1:]
with (root / 'calls.log').open('a') as log:
    log.write(' '.join(args) + '\\n')
if args[:2] == ['config', 'view']:
    print('- username: tester')
elif args[:2] == ['kernels', 'push']:
    folder = Path(args[args.index('-p') + 1])
    shutil.copy(folder / 'kernel-metadata.json', root / 'metadata.json')
    code = (folder / 'run.py').read_text().replace('/kaggle', str(root / 'kaggle'))
    (root / 'kaggle' / 'working').mkdir(parents=True)
    (root / 'run.py').write_text(code)
    subprocess.run([sys.executable, str(root / 'run.py')], check=True)
elif args[:2] == ['kernels', 'status']:
    state = os.environ.get('FAKE_STATE', 'COMPLETE')
    print(args[2] + ' has status "KernelWorkerStatus.' + state + '"')
elif args[:2] == ['kernels', 'output']:
    shutil.copytree(root / 'kaggle' / 'working', args[args.index('-p') + 1])
"""

FAKE_RCLONE = """#!{python}
import json, os, shutil, sys
from pathlib import Path
root = Path(os.environ['FAKE_ROOT'])
args = sys.argv[1:]
def local(path):
    remote, sep, rest = path.partition(':')
    return root / remote / rest if sep and remote in ('mydrive', 'work') else Path(path)
if args[0] == 'listremotes':
    print('work: onedrive\\nmydrive: drive')
elif args[0] == 'lsjson':
    folder = local(args[-1])
    if not folder.is_dir():
        sys.exit(3)
    print(json.dumps([{{'Name': p.name}} for p in folder.iterdir()]))
elif args[0] == 'copyto':
    target = local(args[2])
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(local(args[1]), target)
"""


def install(tmp_path, monkeypatch, name, source):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    cli = bin_dir / name
    cli.write_text(source.format(python=sys.executable) if "{python}" in source else source)
    cli.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_ROOT", str(tmp_path / "fake"))
    (tmp_path / "fake").mkdir(exist_ok=True)
    return tmp_path / "fake"


def finish(manager, job):
    for _ in range(300):
        done = manager.job(job["id"])
        if done["status"] != "running":
            return done
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_kaggle_sends_a_private_kernel_and_collects_outputs(workspace, tmp_path, monkeypatch):
    fake = install(tmp_path, monkeypatch, "kaggle", FAKE_KAGGLE.replace("{python}", sys.executable))
    manager = RemoteManager(workspace, {"kaggle": kaggle})
    done = finish(manager, manager.submit("kaggle", {"gpu": "yes"}, ["data"]))
    assert done["status"] == "completed", done["log"]
    assert done["outputs"] == ["result.txt"]
    metadata = json.loads((fake / "metadata.json").read_text())
    assert metadata["id"] == f"tester/graphimo-{done['id']}"
    assert metadata["is_private"] and metadata["enable_gpu"] and not metadata["enable_internet"]


def test_kaggle_reports_a_failed_kernel(workspace, tmp_path, monkeypatch):
    install(tmp_path, monkeypatch, "kaggle", FAKE_KAGGLE.replace("{python}", sys.executable))
    monkeypatch.setenv("FAKE_STATE", "ERROR")
    manager = RemoteManager(workspace, {"kaggle": kaggle})
    done = finish(manager, manager.submit("kaggle", {}, ["data"]))
    assert done["status"] == "failed" and "status error" in done["error"]


@pytest.mark.parametrize("addon,remote", [(gdrive, "mydrive"), (onedrive, "work")])
def test_cloud_drive_round_trip(workspace, tmp_path, monkeypatch, addon, remote):
    fake = install(tmp_path, monkeypatch, "rclone", FAKE_RCLONE)
    manager = RemoteManager(workspace, {addon.id: addon})
    assert addon.storage.status()["ready"]
    assert manager.stored(addon.id) == []
    name = manager.push(addon.id, "backup.zip")["name"]
    assert (fake / remote / "Graphimo" / name).is_file()
    assert manager.stored(addon.id) == [name]
    restored = Path(manager.pull(addon.id, name)["folder"])
    assert (restored / "main.py").read_text() == PROGRAM


def test_deepnote_runs_in_a_session_and_stops_it(workspace, tmp_path, monkeypatch):
    calls, scope = [], {}

    def api(method, path, data=None):
        calls.append((method, path.split("/")[-1]))
        if path == "/sessions":
            return {"session": {"id": "s1"}}
        if method == "DELETE":
            return {}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exec(data["code"].replace("/tmp/graphimo_", str(tmp_path / "dn_")), scope)
        return {"outputs": [{"output_type": "stream", "name": "stdout", "text": out.getvalue()}]}

    monkeypatch.setenv("DEEPNOTE_TOKEN", "test")
    monkeypatch.setattr(deepnote.compute, "_call", api)
    monkeypatch.setattr(deepnote, "_POLL", 0.05)
    manager = RemoteManager(workspace, {"deepnote": deepnote})
    done = finish(manager, manager.submit("deepnote", {"notebook": "nb"}, ["data"]))
    assert done["status"] == "completed", done["log"]
    assert done["outputs"] == ["result.txt"]
    assert "finished remotely" in done["log"]
    assert calls[-1] == ("DELETE", "s1")


def test_providers_say_what_is_missing(monkeypatch):
    monkeypatch.delenv("DEEPNOTE_TOKEN", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    for provider in (kaggle.compute, deepnote.compute, gdrive.storage, onedrive.storage):
        status = provider.status()
        assert not status["ready"] and status["detail"]
