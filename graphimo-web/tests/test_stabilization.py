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
