import ast
import re
from pathlib import Path
import subprocess
import sys

import pytest


def test_scikit_learn_is_available_through_optional_science_extra():
    pyproject = Path(__file__).parents[1] / "pyproject.toml"
    text = pyproject.read_text()
    science_line = re.search(r"(?m)^science\s*=\s*(\[.*\])$", text)
    full_line = re.search(r"(?m)^full\s*=\s*(\[.*\])$", text)
    required_line = re.search(r"(?m)^dependencies\s*=\s*(\[.*\])$", text)

    assert science_line and full_line and required_line
    science = ast.literal_eval(science_line.group(1))
    full = ast.literal_eval(full_line.group(1))
    required = ast.literal_eval(required_line.group(1))

    assert "scikit-learn" in science
    assert "scikit-learn" in full
    assert not any(item.lower().startswith("scikit-learn") for item in required)


def test_scikit_learn_program_runs_in_graphimo_and_standalone(tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    pytest.importorskip("sklearn")
    from graphimo_core.project import Project

    monkeypatch.setenv("GRAPHIMO_DISABLE_ADDONS", "1")
    source = '''# graphimo:node
def classify(seed: int = 42):
    import numpy as np
    from sklearn.decomposition import PCA
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score
    from sklearn.model_selection import train_test_split

    rng = np.random.default_rng(seed)
    negative = rng.normal(-1, 0.2, size=(40, 4))
    positive = rng.normal(1, 0.2, size=(40, 4))
    x = np.concatenate((negative, positive))
    y = np.concatenate((np.zeros(40), np.ones(40)))
    x_train, x_test, y_train, y_test = train_test_split(
        x, y, random_state=seed, stratify=y
    )
    transform = PCA(n_components=2).fit(x_train)
    classifier = LogisticRegression(max_iter=100).fit(
        transform.transform(x_train), y_train
    )
    return float(accuracy_score(y_test, classifier.predict(transform.transform(x_test))))

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance 12345678
    score = classify()
    pass
    # graphimo:end
'''
    path = tmp_path / "portable_science.py"
    path.write_text(source)
    project = Project(path)
    try:
        project.run("12345678", cascade=False)
        project.worker.join(45)
        assert not project.worker.is_alive()
        assert project.state["12345678"]["status"] == "valid", project.logs
        assert float(project.state["12345678"]["ports"][0]["text"]) > 0.9
    finally:
        project.close()

    blocker = '''
import importlib.abc, runpy, sys
class NoGraphimo(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "graphimo_core" or fullname.startswith("graphimo_core."):
            raise RuntimeError("portable script imported Graphimo")
sys.meta_path.insert(0, NoGraphimo())
runpy.run_path(sys.argv[1], run_name="__main__")
'''
    subprocess.run(
        [sys.executable, "-I", "-c", blocker, str(path)],
        cwd=tmp_path,
        check=True,
        timeout=45,
    )
