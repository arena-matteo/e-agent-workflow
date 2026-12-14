## Task

<!-- Task slug and type: feat / fix / chore. Target: env/dev (task) or main (hotfix / promotion). -->

## What changes

<!-- One or two sentences. Name the component: agent-loop, docs, CI, or the agent-workflow submodule pointer. -->

## Acceptance criteria

<!-- One line per criterion, with the evidence (command and result). -->

- [ ] criterion — evidence

## Checks

- [ ] extension tests pass locally (`python -m unittest discover -s agent-loop/skills/wfx/tests -p "test_*.py"` with `WF_PY` set)
- [ ] core self-test passes if the submodule pointer changed (`python agent-workflow/skills/agent-workflow/wf.py selftest`)
- [ ] `agent-loop/CHANGELOG.md` updated if the change is user-visible
- [ ] the alpha notice is still accurate (`docs/ALPHA_STATUS.md`)
