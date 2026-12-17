"""Portable source exports for Graphimo projects."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

_EXCLUDED = {".git", ".graphimo", ".venv", "__pycache__", "node_modules", "build", "dist"}
_ALLOWED_SUFFIXES = {".py", ".md", ".toml", ".txt", ".yml", ".yaml"}
_MAX_FILES = 2000
_MAX_SOURCE_BYTES = 32 * 1024 * 1024


def python_project_archive(project) -> bytes:
    """Return a bounded ZIP containing the workspace's portable source files."""
    root = Path(project.root).resolve()
    from .experiments import frozen_files
    from .groups import shared_module
    frozen = set(frozen_files(root, project.path.read_text()))
    files = []
    total_bytes = 0
    for path in root.rglob("*"):
        if not path.is_file() or (path.is_symlink() and not shared_module(root, path)):
            continue
        relative = path.relative_to(root)
        if any(part in _EXCLUDED or part.startswith(".") for part in relative.parts):
            continue
        if path.suffix.lower() not in _ALLOWED_SUFFIXES and relative.as_posix() not in frozen:
            continue
        total_bytes += path.stat().st_size
        files.append((path, relative))
        if len(files) > _MAX_FILES or total_bytes > _MAX_SOURCE_BYTES:
            raise ValueError("Python project export exceeds the source size limit")
    if project.path not in [path for path, _ in files]:
        raise ValueError("The active Python notebook is outside the exportable workspace")

    readme = """# Graphimo Python project export

This archive contains the Python notebook and local source modules from the active Graphimo workspace.

## Run

Install the dependencies listed in `requirements.txt` when present, then run the ordinary Python entrypoint or import the Group functions used by your project. Graphimo annotations are comments/decorators on Python functions; the exported source keeps those functions and their local modules together.

This source bundle does not include Graphimo's local runtime state, caches, or credentials.
"""
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path, relative in sorted(files, key=lambda item: str(item[1])):
            archive.write(path, str(relative))
        # Slider values work in plain Python. Ship only their standalone module.
        controls = "graphimo_core/controls.py"
        if controls not in archive.namelist() and any(
            relative.suffix == ".py" and b"graphimo_core.controls" in path.read_bytes()
            for path, relative in files
        ):
            archive.write(Path(__file__).with_name("controls.py"), controls)
        if not any(relative.name.lower() == "readme.md" for _, relative in files):
            archive.writestr("README-graphimo-export.md", readme)
    return output.getvalue()
