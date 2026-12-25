# Contributing to Graphimo

## Repository layout

- `graphimo-web/` contains the standalone application, its Python package, examples and tests.
- `.agents/skills/graphimo/` contains the versioned agent workflow.
- `integrations/zeron/` contains the native [Zeron](https://zeron.sh) extension: a canvas page and agent tools over the local server.
- `docs/images/` contains public documentation images.

The former Zeron/marimo prototype, which is not the extension above, is preserved in the `archive/zeron-plugin` branch. It is not part of the standalone package on `main`.

## Development setup

Use Python 3.10 or later:

```bash
cd graphimo-web
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
```

On Windows, activate the environment with `.venv\Scripts\Activate.ps1`.

Browser tests also require Chromium:

```bash
python -m playwright install chromium
```

## Checks

Run the complete local CI from `graphimo-web/`:

```bash
python scripts/ci.py
```

This compiles the Python sources, checks JavaScript syntax when Node.js is available, and runs pytest. For a faster iteration, run only the relevant tests:

```bash
python -m pytest -q tests/test_agent_feedback_fixes.py
python -m pytest -q tests/test_architecture_browser.py
```

Install the Git hooks from the repository root if you want the same CI to run before each push:

```bash
git config core.hooksPath .githooks
```

## Agent workflows

Follow `AGENTS.md`: review and update `.agents/skills/graphimo/SKILL.md` whenever a change affects an agent workflow. Keep examples generic and free of private paths, project data and credentials. Exercise skill examples on a disposable canvas, not on a real project.
