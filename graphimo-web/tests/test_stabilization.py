import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from graphimo_web.project import Project
from graphimo_web.source import GraphError

ROOT = Path(__file__).parents[1]


def test_core_without_extensions(tmp_path):
    package = tmp_path / "graphimo_web"
    shutil.copytree(ROOT / "graphimo_web", package, ignore=shutil.ignore_patterns("pytorch", "__pycache__"))
    subprocess.run([sys.executable, "-c", """
from graphimo_web.server import presets
from graphimo_web.addons import discover
assert not discover()[0]
assert {p['id'] for p in presets.catalog()} == {'text_stats', 'lfw_classifier'}
"""], cwd=tmp_path, check=True)


def test_disable_extensions(monkeypatch):
    monkeypatch.setenv("GRAPHIMO_DISABLE_ADDONS", "1")
    from graphimo_web import presets
    from graphimo_web.addons import discover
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
    from graphimo_web.scopes import ScopeManager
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
