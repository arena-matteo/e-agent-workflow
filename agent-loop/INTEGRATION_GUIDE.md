# Integration guide

How to install the suite next to agent-workflow 2.x, what each piece does to a project, how teams use it, and how to prove that nothing regressed.

## Prerequisites

- A project that already uses agent-workflow 2.x (`wf adopt` done, `wf doctor` clean). The suite needs `wf.py` only as a command line.
- Python 3.9+ and `pip install -r requirements.txt` (`jsonschema`, the dependency agent-workflow itself uses to validate).
- Nothing else: `wfx` uses the standard library.

## Install

The suite mirrors the layout of agent-workflow, so installing is copying three folders next to the agent-workflow ones. No agent-workflow file is touched, and there are no name clashes (agents `Memory Keeper`, `Evaluator`, `Optimizer`, `Orchestrator`; skills `memory-bank`, `reflection-loop`, `orchestrator`, `wfx`).

**Root layout** (`agents/`, `instructions/`, `skills/` at the project root):

```powershell
$suite = "C:\path\to\agent-loop1.0.0"
foreach ($folder in "agents", "instructions", "skills") { Copy-Item "$suite\$folder\*" ".\$folder\" -Recurse -Force }
```

```bash
SUITE=/path/to/agent-loop1.0.0
for folder in agents instructions skills; do cp -R "$SUITE/$folder/." "./$folder/"; done
```

**GitHub layout** (`.github/agents|instructions|skills`, Copilot harness): the agent files must be rendered for the harness (tool aliases, no handoff block), exactly as `wf adopt --harness copilot` does for agent-workflow's:

```text
python <suite>/skills/wfx/wfx.py render-agents --harness copilot --source <suite>/agents --out .github/agents --root .
copy <suite>/instructions/*  ->  .github/instructions/
copy <suite>/skills/*        ->  .github/skills/
```

`skills/wfx/tests/` is optional in a project; keep it if you want to run the tests there.

Then, from the project root:

```text
python skills/wfx/wfx.py doctor
```

(`.github/skills/wfx/wfx.py` in the GitHub layout.) It checks Python, `jsonschema`, the nine contracts, the agent-workflow version (major 2), the Memory Bank and which pieces are installed. Define a shell alias or function for `python skills/wfx/wfx.py` if you use it often.

The Claude Code layout (`.claude/`) is not rendered by `wfx`: its tool names differ. The files are plain Markdown; adapt the `tools:` list of the four agents by hand.

## Memory Bank bootstrap

```text
python skills/wfx/wfx.py mb init --project-name "Report tool"     # creates the entry templates, never overwrites
#  fill the <FILL...> placeholders: ask the Memory Keeper agent to propose text from the code, then review it yourself
python skills/wfx/wfx.py mb lint
python skills/wfx/wfx.py mb index --apply
python skills/wfx/wfx.py mb context                                # dry run: the block for project-context.md
python skills/wfx/wfx.py mb context --apply                        # human: writes the managed block
```

`mb context --apply` looks for `project-context.md` (or `.github/project-context.md`, or the file given with `--file`). If there is none it creates a draft: sections taken from the Memory Bank entries, `<describe …>` placeholders for the rest, and the managed block. If the file exists it replaces the block between `<!-- memory-bank:begin … -->` and `<!-- memory-bank:end -->`, or appends it when there is none; everything outside the block is yours, and the file's line endings are kept. The block is what the Executor sees (it reads `project-context.md`): pointer to the Memory Bank, safety constraints, frozen paths and verification commands.

A project without a Memory Bank still works: `orch init` says so and continues without a pack.

## `.gitattributes`

Digests are computed over raw bytes. A checkout that rewrites line endings makes `wf validate --check-files` report `Stale artifact`. agent-workflow already asks for this line; the suite's packs, requests, dossiers, seeds and events live in the same folder and need it too:

```text
WORKFLOW_HANDOFFS/** text eol=lf
```

`wfx` writes LF everywhere in `WORKFLOW_HANDOFFS`. `memory-bank/` entries may keep CRLF: `wfx` preserves the style of each file and compares them ignoring line endings.

## Use with a harness

Each agent file has a `handoffs` block (where the harness supports buttons) that follows the flow:

```text
Orchestrator  ->  Memory Keeper  ->  Orchestrator
Orchestrator  ->  Promptizer (agent-workflow)  ->  Prompter  ->  Planner  ->  human approves  ->  Executor
Orchestrator  ->  Evaluator  ->  Optimizer  ->  Orchestrator
```

Without buttons, `python skills/wfx/wfx.py orch next <slug>` prints the same information with the **exact text to paste**, the commands to run and the artifacts involved. The text is self-contained: another person, on another machine, can pick the loop up from the files alone.

Scoped instructions load automatically where the harness supports `applyTo`: `memory-bank/**` (read-only for workflow roles), review files, orchestration files.

## What `wf` does with these files

Probed with the suite's files installed in the same folders as agent-workflow's, root layout, against agent-workflow 2.0.0:

| Command | Result |
| --- | --- |
| `wf adopt --apply` | installs and records only agent-workflow's files; the suite's files are neither listed nor overwritten |
| `wf doctor` | 0 problems, 0 warnings |
| `wf upgrade` | `noop` for everything agent-workflow installed; the suite's files are untouched |
| `wf uninstall --apply` | removes agent-workflow's managed files only; the suite's agents, instructions and skills stay (delete them yourself) |
| `wf render-agents --harness local --source <folder with the suite agents>` | the four agents are reported `unchanged` |
| `wf render-agents --harness copilot` | **blocks with "unknown agent"** when the suite's agents are in the folder it renders (its Copilot profile knows only its own five agents). Render agent-workflow's with `--source` pointing at a folder that holds only its agents, and the suite's with `wfx render-agents --harness copilot` |

## Hooks

agent-workflow's optional guard hook (`wf adopt … --with-hooks`) and the suite coexist without changes:

| Rule | Effect on the suite |
| --- | --- |
| R1 (human-only commands, every agent) | denies `wf approve` and the `--apply` forms of adopt/upgrade/rollback/uninstall. It does **not** know the `wfx` human-only commands |
| R2 (Promptizer, Prompter, Planner may only create files under `WORKFLOW_HANDOFFS/<slug>/`) | compatible: they read the pack, the request and the seed, and never edit them |
| R3 (Executor modifies only the active step's paths, and creates files under its task folder) | compatible: the suite never asks the Executor to edit `memory-bank/`; knowledge changes through proposals applied by the Memory Keeper after a human approval |
| R4 (stop guard) | not affected |

To enforce the `wfx` gates the same way, add a hook of your own (do not edit agent-workflow's) that denies shell commands matching `wfx mb approve`, `wfx orch decide`, `wfx orch close`, `wfx orch accept-reservations` and `wfx mb context --apply` (whatever the path used to call `wfx.py`). The agent files already instruct agents never to run them.

## Verifying that nothing regressed

1. **Before installing**, record the state of what is running: `wf doctor`, and `wf status <slug> --json` and `wf next <slug> --json` for each task in flight (save the output).
2. **Install** the suite (above).
3. **After installing**: `wf doctor` still reports 0 problems; the saved `wf status` / `wf next` outputs are identical; `wf validate <envelope> --check-files` still passes for the tasks in flight.
4. `python skills/wfx/wfx.py doctor` is green.
5. Optional but cheap: run the tests of the suite (`python -m unittest discover -s skills/wfx/tests -p "test_*.py"`). They drive the real `wf` in a scratch project (nothing of yours is touched) and, when `wf.py` belongs to the agent-workflow template folder, fail if that folder changes. Inside an installed project the package-consistency module skips itself and the rest runs.
6. If you keep the agent-workflow template folder, hash it before and after: it must be byte-identical (nothing in the suite writes there).

After **upgrading agent-workflow**, repeat steps 3–5. The integration test shows exactly which interface moved, if any.

## Working as a remote team

The loop is files, so it travels with the repository. Suggested practice:

| Role | Does | Commands |
| --- | --- | --- |
| Loop owner (one at a time per task) | opens the loop, follows `orch next`, records decisions | `wfx orch init / optimize / next / decide / iterate / close` |
| Plan approver | reads the plan revision and approves it in their own terminal | `wf approve …` |
| Reviewers | each writes a review with a lens (`security`, `tests`, `architecture`, …) on the same dossier | `wfx reflect dossier`, a `review.<lens>.r<N>.json`, `wfx validate` |
| Memory curator | reviews proposals like code, approves, applies | `wfx mb propose / approve / apply` |

- Commit the artifacts of a step before handing the loop to someone else; `wfx orch next <slug>` then recomputes the same position on their machine.
- Protect `memory-bank/**` and `WORKFLOW_HANDOFFS/*/plan.*.approved.json` with code owners or branch protection if identity matters: approvals record a name, they do not authenticate it.
- Set `WFX_APPROVER` (or `--actor`) so events and approvals carry a name that means something to your team.
- Two people creating the same revision at the same time cannot overwrite each other (create-only files); the second one gets the next free revision or a merge conflict, never lost work.
- A shared portfolio Memory Bank (decisions that bind several projects) is read with `--extra-kb portfolio=<path>`; changes to it go through proposals against that folder (`--kb-dir`).

## Troubleshooting

| Symptom | Cause | Action |
| --- | --- | --- |
| `wf validate` reports `Stale artifact` for a `kb-pack`, `request` or `change-seed` file | the file changed after it was indexed (often CRLF conversion by git) | restore the file; add the `.gitattributes` line; or ask for a new revision and a brief/prompt/plan revision that indexes it |
| `wf validate` reports `Missing artifact` | an indexed sidecar was deleted | restore it from version control; never delete indexed files |
| `wfx doctor`: `jsonschema` missing | dependency not installed | `pip install -r requirements.txt` |
| `wfx doctor`: `wf.py` not found | `wf` is not in the project's skills folders nor next to the suite | `--wf PATH` or `WF_PY` |
| `wfx doctor`: agent-workflow version rejected | major version other than 2 | use a suite release that supports it |
| `wf render-agents --harness copilot`: unknown agent | the suite's agents are in the folder it renders | see the table above |
| `wfx orch next` says `context` again | a new iteration, or no pack was frozen for this one | `wfx mb pack <slug> --query "…"` |
| `wfx mb apply`: the file changed since the proposal was written | someone edited the entry meanwhile | write a new proposal, or `--rebase` after checking the headings |
| Gate says `RE-REVIEW` | the delivery changed after the dossier, or a review does not validate | new dossier and review |
| `orch optimize` fails a quality check | see the check name | fix the input; do not use `--force` to publish |

## Removing the suite

Delete the four agent files, the three instruction files and the four skill folders. Keep what the loops produced: `memory-bank/` is your knowledge, and the files under `WORKFLOW_HANDOFFS/<slug>/context|reflection|orchestration/` are indexed by envelopes (deleting them makes `wf validate --check-files` fail with `Missing artifact`). `wf uninstall` does not remove the suite.
