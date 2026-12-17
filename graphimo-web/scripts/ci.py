#!/usr/bin/env python3
"""Omniscient local CI runner for Graphimo: Python compile, JS syntax, and full pytest suite."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def main() -> int:
    run([sys.executable, "-m", "compileall", "-q", "graphimo_core", "tests"])

    node = shutil.which("node")
    if node:
        js_files = sorted(
            str(p.relative_to(ROOT))
            for p in (ROOT / "graphimo_core").rglob("*.js")
            if "xterm" not in p.parts
        )
        for js in js_files:
            run([node, "--check", js])

    run([sys.executable, "-m", "pytest", "-q", *sys.argv[1:]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
