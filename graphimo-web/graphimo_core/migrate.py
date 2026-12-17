"""Migrate direct imports of the pre-rename controls in one canvas, with undo."""
import argparse
import ast
from pathlib import Path
from .project import Project


def migrate(path):
    project = Project(path)
    try:
        return migrate_project(project)
    finally:
        project.close()


def migrate_project(project):
    source = project.model.source
    lines = source.splitlines(keepends=True)
    for node in reversed(list(ast.walk(ast.parse(source)))):
        if isinstance(node, ast.ImportFrom) and not node.level and node.module == 'graphimo_web.controls':
            start = node.col_offset
            line = lines[node.lineno-1].encode()
            if b'graphimo_web.controls' not in line[start:]:
                raise ValueError('Multiline module path requires manual review')
            replacement = line[start:].replace(b'graphimo_web.controls', b'graphimo_core.controls', 1)
            if (len(node.names) == 1 and node.names[0].name == 'slider'
                    and not line[:start].strip() and node.end_lineno == node.lineno):
                indent = line[:start].decode()
                name = node.names[0].asname or 'slider'
                lines[node.lineno-1] = (
                    f"{indent}try:\n{indent}    {replacement.decode().rstrip()}\n"
                    f"{indent}except ModuleNotFoundError as exc:\n"
                    f"{indent}    if exc.name != 'graphimo_core':\n{indent}        raise\n"
                    f"{indent}    def {name}(label, minimum, maximum, value=None, step=None, name=None):\n"
                    f"{indent}        from types import SimpleNamespace\n"
                    f"{indent}        return SimpleNamespace(value=minimum if value is None else value)\n"
                )
            else:
                lines[node.lineno-1] = (line[:start] + replacement).decode()
    updated = ''.join(lines)
    if updated != source:
        from .project import atomic_text
        backup = project.meta / ('before-rename-' + project.hash(source) + '.txt')
        if not backup.exists():
            atomic_text(backup, source)
        if backup.read_text() != source:
            raise ValueError('Pre-migration backup mismatch')
        project.edit('source', {'source':updated, 'revision':project.revision})
    return updated != source


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('canvas', type=Path)
    print('Updated' if migrate(parser.parse_args().canvas) else 'No matching imports')
