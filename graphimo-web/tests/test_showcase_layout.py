"""The web showcase stays compact and excludes notebook-only examples."""
from graphimo_core.showcase import create
from graphimo_core.project import Project


def test_showcase_is_compact_python_ml_graph_without_notebook_only_nodes(tmp_path):
    path = create(tmp_path)
    project = Project(path)
    try:
        functions = {instance.function for instance in project.model.instances.values()}
        assert functions == {'dataset', 'preprocessing'}
        assert len(project.model.edges()) == 1
        xs = [point['x'] for point in project.layout.values()]
        ys = [point['y'] for point in project.layout.values()]
        assert max(xs) - min(xs) <= 380
        assert max(ys) - min(ys) <= 400
    finally:
        project.close()
