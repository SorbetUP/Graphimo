"""Migrate direct imports of the pre-rename controls in one canvas, with undo."""
import argparse
import ast
from pathlib import Path
from .project import Project


def migrate(path):
    project = Project(path)
    try:
        source = project.model.source
        lines = source.splitlines(keepends=True)
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.ImportFrom) and not node.level and node.module == 'graphimo_web.controls':
                start = node.col_offset
                line = lines[node.lineno-1].encode()
                if b'graphimo_web.controls' not in line[start:]:
                    raise ValueError('Multiline module path requires manual review')
                lines[node.lineno-1] = (line[:start] + line[start:].replace(
                    b'graphimo_web.controls', b'graphimo_core.controls', 1)).decode()
        updated = ''.join(lines)
        if updated != source:
            project.edit('source', {'source':updated, 'revision':project.revision})
        return updated != source
    finally:
        project.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('canvas', type=Path)
    print('Updated' if migrate(parser.parse_args().canvas) else 'No matching imports')
