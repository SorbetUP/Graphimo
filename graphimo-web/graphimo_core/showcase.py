"""Create a fresh Python/ML demo project; never overwrite existing user files."""
from pathlib import Path
import sys
from .project import Project
from .scopes import ScopeManager

SOURCE = '"""Graphimo showcase. Ordinary Python; no Graphimo import required."""\n# graphimo:node\ndef dataset(n: int = 80):\n    import numpy as np\n    import pandas as pd\n    rng = np.random.default_rng(42)\n    x = rng.normal(size=n)\n    return pd.DataFrame({"x": x, "y": 0.8*x + rng.normal(size=n)*0.4, "class": x > 0})\n\nif __name__ == "__main__":\n    # graphimo:run\n    # graphimo:instance 1a2b3c4d\n    g_dataset = dataset()\n    # graphimo:end\n'

def create(folder):
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'showcase.py'
    if path.exists():
        raise FileExistsError(path)
    path.write_text(SOURCE, encoding='utf-8')
    project = Project(path)
    try:
        group = ScopeManager(project).create('preprocessing')
        group_id = group['instance']
        project.edit('binding', {'id': group_id, 'input': 'value', 'expression': 'g_dataset'})
        positions = {
            '1a2b3c4d': (40, 110),
            group_id: (365, 110),
        }
        for ident, (x, y) in positions.items():
            project.set_layout(ident, x, y)
    finally:
        project.close()
    return path


if __name__ == '__main__':
    print(create(sys.argv[1]))
