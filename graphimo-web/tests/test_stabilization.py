import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from graphimo_core.project import Project
from graphimo_core.source import GraphError

ROOT = Path(__file__).parents[1]


def test_core_without_extensions(tmp_path):
    package = tmp_path / "graphimo_core"
    shutil.copytree(ROOT / "graphimo_core", package, ignore=shutil.ignore_patterns("pytorch", "monitor", "dvc", "presentation", "colab", "kaggle", "deepnote", "gdrive", "onedrive", "remote", "__pycache__"))
    subprocess.run([sys.executable, "-c", """
from graphimo_core.server import presets
from graphimo_core.addons import discover
assert not discover()[0]
assert {p['id'] for p in presets.catalog()} == {'text_stats', 'lfw_classifier'}
"""], cwd=tmp_path, check=True)


def test_disable_extensions(monkeypatch):
    monkeypatch.setenv("GRAPHIMO_DISABLE_ADDONS", "1")
    from graphimo_core import presets
    from graphimo_core.addons import discover
    assert not discover()[0]
    assert len(presets.catalog()) == 2


def test_reopen_history(tmp_path):
    path = shutil.copy(ROOT / "examples/demo.py", tmp_path)
    p = Project(path)
    original = p.model.source
    ident = p.edit("add", {"function": "generate"})["id"]
    p.set_layout(ident, 100, 200)
    p.close()
    p = Project(path)
    assert p.edit("undo", {})["ok"]
    assert p.layout[ident] == {"x": 80, "y": 80}
    assert p.edit("undo", {})["ok"]
    assert p.model.source == original
    p.close()
    p = Project(path)
    assert p.edit("redo", {})["ok"]
    assert p.edit("redo", {})["ok"]
    assert p.layout[ident]["x"] == 100
    p.close()


def test_stale_layout_writer(tmp_path):
    path = shutil.copy(ROOT / "examples/demo.py", tmp_path)
    a, b = Project(path), Project(path)
    a.set_layout("1a2b3c4d", 100, 200)
    with pytest.raises(GraphError):
        b.set_layout("2a2b3c4d", 200, 300)
    a.close()
    b.close()


def test_group_move_undo(tmp_path):
    from graphimo_core.scopes import ScopeManager
    p = Project(shutil.copy(ROOT / "examples/demo.py", tmp_path))
    groups = ScopeManager(p)
    scope = groups.create_from_selection("whole", list(p.model.instances))["scope"]
    groups.layout(scope, "group_inputs", 100, 150)
    assert p.edit("undo", {})["ok"]
    assert groups.view(scope)["instances"]
    assert not p.read_json("group_layout.json", {})
    p.close()


def test_agent_after_reopen(tmp_path):
    path = shutil.copy(ROOT / "examples/demo.py", tmp_path)
    p = Project(path)
    p.log("system", "builder · edit/add", kind="agent")
    p.close()
    p = Project(path)
    assert p.logs[-1]["text"] == "builder · edit/add"
    p.close()


def test_layout_changes_revision(tmp_path):
    p = Project(shutil.copy(ROOT / "examples/demo.py", tmp_path))
    revision = p.revision
    p.set_layout("1a2b3c4d", 100, 200)
    assert p.revision > revision
    p.close()


def test_previous_result_survives_failure(tmp_path, monkeypatch):
    path = shutil.copy(ROOT / "examples/demo.py", tmp_path)
    p = Project(path)
    ident = "1a2b3c4d"
    p.run(ident, cascade=False)
    p.worker.join(45)
    previous = p.state[ident].copy()
    assert previous["status"] == "valid"
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("disk full")
        patch.setattr(p, "persist", fail)
        p.run(ident, cascade=False)
        p.worker.join(45)
    try:
        assert p.state[ident]["status"] == "error"
        assert p.state[ident]["ports"] == previous["ports"]
        assert p.state[ident]["version"] == previous["version"]
        assert len(p.history[ident]) == 1
    finally:
        p.close()
    p = Project(path)
    p.restore(ident, previous["version"])
    assert p.state[ident]["ports"] == previous["ports"]
    p.close()


def test_stale_function_save(tmp_path):
    p = Project(shutil.copy(ROOT / "examples/demo.py", tmp_path))
    source = "# graphimo:node\n" + p.model.definitions["generate"].source
    p.edit("function", dict(name="generate", source=source.replace("42", "43")))
    with pytest.raises(GraphError, match="changed"):
        p.edit("function", dict(name="generate", expected_source=source,
                                source=source.replace("42", "44")))
    p.close()


def test_export_controls(tmp_path):
    import io
    import zipfile
    from graphimo_core.python_export import python_project_archive
    path = Path(shutil.copy(ROOT / "examples/demo.py", tmp_path))
    path.write_text("from graphimo_core.controls import slider\nassert slider('x', 0, 10, 4).value == 4\n" + path.read_text())
    p = Project(path)
    out = tmp_path / "out"
    with zipfile.ZipFile(io.BytesIO(python_project_archive(p))) as archive:
        archive.extractall(out)
    p.close()
    subprocess.run([sys.executable, "-S", "-E", "-c", "import demo"], cwd=out, check=True)


@pytest.mark.parametrize("kind", ["group", "meta", "nested"])
def test_add_is_one_edit(tmp_path, kind):
    from graphimo_core.scopes import ScopeManager
    from graphimo_core.extensions import ExtensionManager
    p = Project(shutil.copy(ROOT / "examples/demo.py", tmp_path))
    groups = ScopeManager(p)
    parent = groups.create("outer")["scope"] if kind == "nested" else None
    before = p.graph_snapshot()
    if kind == "meta":
        ExtensionManager(p).create("byhand.pytorch", "Net", {"template": "sequential"})
    else:
        groups.create("inner", parent)
    after = p.graph_snapshot()
    assert p.edit("undo", {})["ok"]
    assert p.graph_snapshot() == before
    assert p.edit("redo", {})["ok"]
    assert p.graph_snapshot() == after
    p.close()


def test_personal_library_is_explicit(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from graphimo_core.server import create_app
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    p = Project(shutil.copy(ROOT / "examples/demo.py", tmp_path))
    with TestClient(create_app(p, token="test"), headers={"X-Graphimo-Token":"test"}) as client:
        assert client.get("/api/library").json()["Personal"] == []
        for _ in range(2):
            assert client.post("/api/library/save", json={"name":"generate"}).is_success
        assert client.get("/api/library").json()["Personal"] == ["generate"]
        assert not client.post("/api/library/add", json={"name":"generate"}).is_success
    other = tmp_path / "other.py"
    other.write_text("if __name__ == '__main__':\n    # graphimo:run\n    pass\n    # graphimo:end\n")
    p = Project(other)
    with TestClient(create_app(p, token="test"), headers={"X-Graphimo-Token":"test"}) as client:
        assert client.post("/api/library/add", json={"name":"generate"}).is_success
        assert "def generate(" in other.read_text()
        assert p.edit("undo", {})["ok"]
        assert "def generate(" not in other.read_text()


def test_pipeline_without_addons_and_portable_export(tmp_path, monkeypatch):
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from io import BytesIO
    from threading import Thread
    from zipfile import ZipFile
    from graphimo_core.python_export import python_project_archive

    monkeypatch.setenv("GRAPHIMO_DISABLE_ADDONS", "1")
    (tmp_path / "data.csv").write_text("1,3\n2,5\n3,7\n4,9\n")
    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    path = tmp_path / "pipeline.py"
    path.write_text(f"""# graphimo:node
def download():
    from urllib.request import urlopen
    with urlopen('http://127.0.0.1:{server.server_port}/data.csv', timeout=5) as response:
        return response.read().decode()

# graphimo:node
def transform(raw):
    return [list(map(float, row.split(','))) for row in raw.splitlines()]

# graphimo:node
def train(rows):
    import statistics
    return list(statistics.linear_regression(*zip(*rows)))

# graphimo:node
def predict(model):
    return [model[0] * x + model[1] for x in (5, 6)]

# graphimo:node
def visualize(values):
    import matplotlib.pyplot as plt
    assert values == [11, 13]
    fig, ax = plt.subplots()
    ax.plot(values)
    fig.savefig('result.png')
    return fig

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 11111111
    raw = download()
    # graphimo:instance 22222222
    rows = transform(raw=raw)
    # graphimo:instance 33333333
    model = train(rows=rows)
    # graphimo:instance 44444444
    values = predict(model=model)
    # graphimo:instance 55555555
    fig = visualize(values=values)
    pass
    # graphimo:end
""")
    try:
        p = Project(path)
        try:
            p.run("11111111")
            p.worker.join(45)
            assert all(s["status"] == "valid" for s in p.state.values()), p.logs
            assert any("image/png" in o for o in p.state["55555555"]["outputs"])
            out = tmp_path / "export"
            with ZipFile(BytesIO(python_project_archive(p))) as archive:
                archive.extractall(out)
            subprocess.run([sys.executable, "-I", path.name], cwd=out, check=True, timeout=45)
            assert (out / "result.png").read_bytes().startswith(b"\x89PNG")
        finally:
            p.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_old_checkpoint_not_presented_as_current(tmp_path):
    p = Project(shutil.copy(ROOT / "examples/demo.py", tmp_path))
    ident = "1a2b3c4d"
    try:
        p.run(ident, cascade=False)
        p.worker.join(45)
        version = p.state[ident]["version"]
        p.edit("binding", {"id": ident, "input": "n", "expression": "7"})
        p.restore(ident, version)
        runtime = next(n["runtime"] for n in p.view()["instances"] if n["id"] == ident)
        assert runtime["historical"]
        assert runtime["status"] == "stale"
        p.run("2a2b3c4d", cascade=False)
        p.worker.join(45)
        child = next(n["runtime"] for n in p.view()["instances"] if n["id"] == "2a2b3c4d")
        assert child["historical"] and child["status"] == "stale"
    finally:
        p.close()


def test_two_processes_cannot_commit_the_same_base(tmp_path):
    path = shutil.copy(ROOT / "examples/demo.py", tmp_path)
    other = Project(path)
    script = """
import sys, time
from graphimo_core.project import Project
p = Project(sys.argv[1])
check = p.check_disk
def slow_check():
    check()
    print('checked', flush=True)
    time.sleep(0.6)
p.check_disk = slow_check
p.edit('add', {'function': 'generate'})
p.close()
"""
    child = subprocess.Popen([sys.executable, "-c", script, path], cwd=ROOT,
                             stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "checked"
        with pytest.raises(GraphError, match="changed"):
            other.edit("add", {"function": "plot"})
        assert child.wait(timeout=10) == 0
        other.reload()
        assert len(other.model.instances) == 5
    finally:
        other.close()
        child.wait(timeout=10)


def test_two_sessions_keep_both_checkpoints(tmp_path):
    path = shutil.copy(ROOT / "examples/demo.py", tmp_path)
    first, second = Project(path), Project(path)
    ident = "1a2b3c4d"
    try:
        for project in (first, second):
            project.run(ident, cascade=False)
            project.worker.join(45)
            assert project.state[ident]["status"] == "valid"
        records = second.read_json("history.json", {})[ident]
        assert [r["id"] for r in records] == [p.state[ident]["version"] for p in (first, second)]
    finally:
        first.close()
        second.close()


def test_stale_group_session_cannot_replace_undo_history(tmp_path):
    from graphimo_core.scopes import ScopeManager
    path = shutil.copy(ROOT / "examples/demo.py", tmp_path)
    a = Project(path)
    scope = ScopeManager(a).create("nested")["scope"]
    b = Project(path)
    try:
        ScopeManager(a).edit(scope, "add_input", {"name": "features"})
        with pytest.raises(GraphError, match="changed"):
            ScopeManager(b).edit(scope, "add_input", {"name": "labels"})
        b.reload()
        ScopeManager(b).edit(scope, "add_input", {"name": "labels"})
        assert b.edit("undo", {})["ok"]
        assert "features" in (tmp_path / scope).read_text()
        assert b.edit("undo", {})["ok"]
        assert "features" not in (tmp_path / scope).read_text()
    finally:
        a.close()
        b.close()


@pytest.mark.parametrize("op", ["source", "undo", "delete_many"])
def test_stale_canvas_action_keeps_agent_edit(tmp_path, op):
    p = Project(shutil.copy(ROOT / "examples/demo.py", tmp_path))
    try:
        draft = dict(source=p.model.source, revision=p.revision, ids=["1a2b3c4d"])
        p.edit("add", {"function": "generate"})
        saved = p.path.read_text()
        with pytest.raises(GraphError, match="Canvas changed"):
            p.edit(op, draft)
        assert p.path.read_text() == saved == p.model.source
    finally:
        p.close()
