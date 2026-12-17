#!/bin/bash
# Local, non-root installation. Run from Finder or Terminal on macOS.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo 'Python 3.10+ required. Install Python 3.12 from python.org or Homebrew.' >&2
  exit 1
fi
if ! "$PYTHON_BIN" -c 'import sys; sys.exit(sys.version_info < (3,10))'; then
  echo 'Python 3.10+ required (3.12 recommended).' >&2
  exit 1
fi
if [ ! -x .venv/bin/python ]; then
  "$PYTHON_BIN" -m venv .venv
fi
PROFILE=${GRAPHIMO_PROFILE:-core}
if [ "${GRAPHIMO_LIGHT:-0}" = "1" ]; then PROFILE=science; fi
MARKER=".venv/.graphimo-v1-rc5-${PROFILE}-installed"
if [ ! -f "$MARKER" ]; then
  echo 'Installing Graphimo into the local virtual environment…'
  if [ "$PROFILE" = core ]; then
    .venv/bin/python -m pip install -e .
  else
    .venv/bin/python -m pip install -e ".[${PROFILE}]"
  fi
  touch "$MARKER"
fi
if [ "$#" -eq 0 ]; then
  mkdir -p workspace
  if [ "$PROFILE" = core ]; then
    if [ ! -f workspace/main.py ]; then .venv/bin/python -m graphimo_web.new workspace/main.py; fi
    set -- "$ROOT/workspace/main.py"
  else
  if [ ! -f workspace/showcase.py ]; then
    .venv/bin/python -m graphimo_web.showcase workspace
  fi
  set -- "$ROOT/workspace/showcase.py"
  fi
fi
exec .venv/bin/python -m graphimo_web "$@"
