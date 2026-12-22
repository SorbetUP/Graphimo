# Graphimo maintenance

For every Graphimo change, review and update `.agents/skills/graphimo/SKILL.md` in the same change to keep agent workflows accurate. If the change has no impact on the skill, state that in the handoff instead of adding a changelog entry. Keep examples generic and free of private paths, identifiers, project data and credentials. Use the repository file as the source of truth for local installations.

Run the skill examples against a disposable canvas from `graphimo-web/` with `rtk .venv/bin/python -m pytest -q tests/test_agent_feedback_fixes.py -k skill`. Also exercise any affected workflow the example does not cover.
