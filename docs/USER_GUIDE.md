# e-agent-workflow — User Guide

> [!WARNING]
> **Alpha.** Commands, contracts and file formats may change between versions, and the stack has not been tested thoroughly on real enterprise projects. Start with a pilot. See [ALPHA_STATUS.md](./ALPHA_STATUS.md).

This guide explains what e-agent-workflow is for, the concepts behind it, how to install it into a project, and how to run a complete **governed loop**: from a business request to accepted, reviewed, documented code and updated project knowledge.

Contents

1. [What it is for](#1-what-it-is-for)
2. [Concepts](#2-concepts)
3. [Roles: agents and people](#3-roles-agents-and-people)
4. [Installation](#4-installation)
5. [Bootstrapping the Memory Bank](#5-bootstrapping-the-memory-bank)
6. [A governed loop, step by step](#6-a-governed-loop-step-by-step)
7. [Human gates](#7-human-gates)
8. [Files produced](#8-files-produced)
9. [Using only part of the stack](#9-using-only-part-of-the-stack)
10. [Working as a team](#10-working-as-a-team)
11. [Command reference](#11-command-reference)
12. [Troubleshooting](#12-troubleshooting)
13. [FAQ](#13-faq)

---

## 1. What it is for

AI coding agents can produce a lot of change quickly. In an enterprise that speed is only useful if the change is **controlled**:

- someone accountable **approved** what the agent was going to do, before it did it;
- every step was **verified** by a deterministic check, with stored evidence;
- the result was **reviewed** against the agreed acceptance criteria before being accepted;
- the agent worked from the **organisation's knowledge** (architecture, conventions, safety rules), not from guesses;
- the knowledge itself changes only through **reviewed proposals**;
- an auditor, a new team member or another site can **reconstruct** what happened from the repository alone.

e-agent-workflow provides that control as a set of agent definitions, skills and two small command lines (`wf` for the core, `wfx` for the extensions). It does not host anything, call any model API or require a server: it works with the AI tool you already use and stores everything as files in your repository.

### Typical enterprise use cases

| Use case | What the stack adds |
| --- | --- |
| Feature development in a regulated product | Approved plans, evidence per step, review gate, audit trail per change |
| Maintenance of a large legacy codebase | Memory Bank with architecture, frozen paths and verification commands, so agents do not rediscover (or break) the same things |
| Security-sensitive changes | Review lenses (for example `security`), HIGH-risk approval rules, frozen paths, human decision before acceptance |
| Distributed teams across time zones | Derived state: anyone picks up a loop from the files with `wfx orch next` |
| Post-release fixes and change requests | Change path with regression baseline, post-change run and quality certificate; iterations stay linked to the original task |
| Cross-project architecture decisions | ADRs in the Memory Bank, optional read-only portfolio Memory Banks (`--extra-kb`) |

## 2. Concepts

### Two layers

| Layer | Component | Responsibility |
| --- | --- | --- |
| **Process** | agent-workflow 2.0 (`agent-workflow/`) | Turn one request into one approved plan and execute it one verified step at a time |
| **Governance around the process** | agent-loop 1.0 (`agent-loop/`) | Feed the process with governed knowledge, coordinate the whole loop, review what was delivered, decide, iterate, learn |

The extensions **never modify** the core: they call it only through its public command line (`wf status --json`, `wf next --json`, `wf validate`) and add their own files next to its files. You can upgrade the core independently.

### The governed loop

```text
 request ─► Orchestrator (optimize) ─► Promptizer ─► Prompter ─► Planner ─► HUMAN approves plan ─► Executor (step by step)
               ▲      ▲                                                                                  │
               │      └── frozen Memory Bank context pack                                                ▼
               │                                                                     Evaluator (dossier + review)
               │                                                                                         │
               └──── iterate (change seed) ◄──── HUMAN decides: accept / iterate / escalate / stop ◄─────┘
                                                        │ accept
                                                        ▼
                                  Optimizer (learnings) ─► proposal ─► HUMAN approves ─► Memory Bank updated ─► HUMAN closes
```

### Key ideas

| Idea | Meaning |
| --- | --- |
| **Handoff envelope** | Every core artifact (brief, prompt, plan, report) is a versioned JSON document validated against a schema |
| **Content-bound approval** | An approval stores a SHA-256 digest of exactly what was reviewed; any later edit is detected |
| **Frozen context pack** | At the start of a task, the relevant Memory Bank entries are copied into the task folder with their digest. The task works from that snapshot even if the Memory Bank changes meanwhile; `wfx mb drift` tells you when it is stale |
| **Sidecar artifacts** | The extensions write only their own files (`context/`, `reflection/`, `orchestration/` inside the task folder, and `memory-bank/`), create-only and revisioned (`r1`, `r2`, …) |
| **Derived state** | The position of a loop is computed from the files every time. There is no state database that can drift |
| **Autonomy level 0** | Nothing launches an agent automatically. `orch next` prints who acts next and the exact text; a person (or a handoff button) launches it |

## 3. Roles: agents and people

### Agents

| Agent | Component | Job | Never |
| --- | --- | --- | --- |
| **Orchestrator** | agent-loop | Entry point; optimizes the raw request into a request packet; tells who acts next | Edit code, approve, decide |
| **Memory Keeper** | agent-loop | Maintains Memory Bank entries; drafts proposals; freezes context packs | Change the Memory Bank without an approved proposal |
| **Promptizer** | core | Classifies the request, writes the Task Brief | Plan, edit files |
| **Prompter** | core | Technical prompt with acceptance criteria and DONE WHEN | Plan, implement |
| **Planner** | core | Smallest plan: atomic steps, checks, risk | Implement, approve |
| **Executor** | core | One approved step and its check, with evidence | Expand scope, skip checks, approve |
| **Evaluator** | agent-loop | Reviews the delivered task (code, tests, criteria), optionally with a lens | Fix the code itself, decide |
| **Optimizer** | agent-loop | Turns open findings into a change seed and learnings into Memory Bank proposals | Apply changes, decide |
| **MCP Agent** (optional) | core | Retrieves external evidence when a person asks | Decide, edit files |

### People

| Person | Responsibility | Commands only they run |
| --- | --- | --- |
| **Requester** | States the business need and accepts the outcome | — |
| **Loop owner** | Drives one task's loop, carries the handoffs | `wfx orch init`, `optimize`, `iterate` (with the agents) |
| **Plan approver** | Reviews and approves the exact plan revision | `wf approve` |
| **Decision maker** | Decides after the review gate | `wfx orch decide`, `wfx orch accept-reservations`, `wfx orch close` |
| **Knowledge curator** | Reviews and approves Memory Bank changes | `wfx mb approve`, `wfx mb context --apply` |
| **Reviewers** | Optional human review on top of the Evaluator's | — |

In a small team one person can hold several of these responsibilities; in an enterprise they are typically separated (see [ENTERPRISE_ADOPTION.md](./ENTERPRISE_ADOPTION.md)).

## 4. Installation

### Requirements

- Python **3.9+** for both command lines (standard library only). Python **3.11+** and `jsonschema >= 4.23.0` for validation, approvals and the Executor's preflight.
- `git` (recommended: the loop is designed to live in a repository).
- An AI tool that can load custom agents, instructions and skills from folders of the repository.

### Get the stack

```sh
git clone --recurse-submodules https://github.com/arena-matteo/e-agent-workflow.git
cd e-agent-workflow
python -m pip install -r agent-loop/requirements.txt
```

If you cloned without `--recurse-submodules`: `git submodule update --init`.

Verify both components:

```sh
python agent-workflow/skills/agent-workflow/wf.py selftest
WF_PY=agent-workflow/skills/agent-workflow/wf.py python -m unittest discover -s agent-loop/skills/wfx/tests -p "test_*.py"
```

(On Windows PowerShell set the variable with `$env:WF_PY = "agent-workflow\skills\agent-workflow\wf.py"`.)

### Install into a project

The commands below use the **root layout** (`agents/`, `instructions/`, `skills/` at the project root) and assume `STACK=/path/to/e-agent-workflow`.

**1. The core method**

```sh
cd /path/to/your-project
python $STACK/agent-workflow/skills/agent-workflow/wf.py detect
python $STACK/agent-workflow/skills/agent-workflow/wf.py adopt --layout template           # dry run
python $STACK/agent-workflow/skills/agent-workflow/wf.py adopt --layout template --apply   # backup + journal first
python skills/agent-workflow/wf.py doctor
```

`wf adopt` never edits project code, writes a draft `project-context.md` and can be undone with `wf rollback --apply`.

**2. The enterprise extensions**

```sh
for folder in agents instructions skills; do cp -R $STACK/agent-loop/$folder/. ./$folder/; done
python skills/wfx/wfx.py doctor
```

`wfx doctor` checks Python, jsonschema, the nine contracts, the agent-workflow version (major 2), the Memory Bank and which pieces are installed.

**3. Line endings** — add to the project's `.gitattributes` (digests are computed over raw bytes):

```text
WORKFLOW_HANDOFFS/** text eol=lf
```

**Other layouts.** For the GitHub/Copilot layout (`.github/agents|instructions|skills`) render the agents for the harness: `wf adopt --harness copilot` for the core and `wfx render-agents --harness copilot --source $STACK/agent-loop/agents --out .github/agents --root .` for the extensions. For other tools, adapt the `tools:` list of the agent files by hand. Details: [agent-loop/INTEGRATION_GUIDE.md](../agent-loop/INTEGRATION_GUIDE.md).

Tip: define aliases.

```sh
alias wf='python skills/agent-workflow/wf.py'
alias wfx='python skills/wfx/wfx.py'
```

The rest of this guide uses `wf` and `wfx`.

### Before installing on a project with work in flight

Record the state first, install, then compare: `wf doctor` must stay clean and `wf status <slug> --json` / `wf next <slug> --json` must be identical for every task in flight. The integration guide has the full no-regression checklist.

## 5. Bootstrapping the Memory Bank

The Memory Bank is a folder of small Markdown entries (`memory-bank/`) with front matter and identified facts (`[ID-n]`). Entry kinds: `core`, `safety`, `verification`, `topic`, `volatile`, `decision`.

```sh
wfx mb init --project-name "Payments service"    # creates the entry templates, never overwrites
```

It creates entries such as `project-brief.md`, `architecture.md`, `conventions.md`, `tech-stack.md`, `safety.md`, `verification.md`, `glossary.md`, `active-context.md`, `progress.md`. Architecture decision records go in `memory-bank/decisions/ADR-*.md` (template in `agent-loop/skills/memory-bank/templates/adr.template.md`).

Fill the `<FILL…>` placeholders. A good practice: ask the **Memory Keeper** agent to propose text from the code, then review it yourself like a code review. Pay special attention to:

- `safety.md`: constraints (`[SAFE-n]`) and **frozen paths** the Executor must never touch;
- `verification.md`: the real check commands (`[VER-n]`), which become acceptance checks.

Then:

```sh
wfx mb lint                    # front matter, ids, facts, size, secret-looking text, index freshness
wfx mb index --apply           # regenerates index.json and 00-index.md
wfx mb context                 # dry run: the block for project-context.md
wfx mb context --apply         # HUMAN: writes the managed block the Executor reads
```

Commit `memory-bank/` and `project-context.md`. From now on the Memory Bank changes only through proposals (section 6.7).

A project without a Memory Bank still works: `orch init` says so and continues without a context pack.

## 6. A governed loop, step by step

Example: slug `refund-export`, request "Add a CSV export of refunds to the back office". At any moment:

```sh
wfx orch status refund-export     # where the loop stands
wfx orch next refund-export       # phase, who acts, the exact text to paste, the commands
```

### 6.1 Open the loop

```sh
wfx orch init refund-export --request "Add a CSV export of refunds to the back office"
```

This opens the loop, records the raw request (refusing secret-looking text) and **freezes the Memory Bank context** into `WORKFLOW_HANDOFFS/refund-export/context/kb-pack.r1.{md,json}`. Use `--query`, `--tag` or `--path` to steer which entries are selected.

### 6.2 Optimize the request (Orchestrator)

Paste the text from `orch next` to the **Orchestrator** agent. It turns the raw request into an **optimized request packet**: a single objective, task class, allowed paths, exclusions, constraints from the Memory Bank, checkable acceptance hints (`COMMAND => EXPECTED`), non-goals, assumptions, open questions. It records it with:

```sh
wfx orch optimize refund-export --objective "..." --accept "python -m pytest tests/test_export.py => exit code 0" ...
```

Deterministic quality checks (for example `no-secrets`) run on the packet; fix the input rather than using `--force`.

### 6.3 The core chain (agent-workflow)

`orch next` now hands over to the core, fed with the request packet and the context pack:

1. **Promptizer** → `brief.r1.json` (indexes the pack and the request as artifacts with their digests).
2. **Prompter** → `prompt.r1.json` with acceptance criteria and DONE WHEN.
3. **Planner** → `plan.r1.json`: atomic steps, one check each, risk levels.
4. **You approve**, in your own terminal:

   ```sh
   wf approve WORKFLOW_HANDOFFS/refund-export/plan.r1.json
   ```

5. **Executor**, one step per session: `wf step start` → change → `wf check` → `wf report` → `wf step finish`. Each step ends PASS, FAIL or BLOCKED with evidence. `wf next refund-export` prints the next handoff.

The core's own [user guide](https://github.com/arena-matteo/agent-workflow/blob/main/docs/USER_GUIDE.md) explains this chain in detail.

### 6.4 Evaluate (Evaluator)

When the plan is delivered, `orch next` moves to `evaluate`:

```sh
wfx reflect dossier refund-export
```

The **dossier** (`reflection/dossier.r1.{md,json}`) gathers, through the public `wf` interface: the criteria trace (criterion → check → step → result), delivered files, integrity of the artifacts, change-assurance status, Memory Bank constraints and signals. The **Evaluator** agent reads it, reviews code and tests against the approved criteria and writes `reflection/review.r1.json` (validated with `wfx validate`). Several Evaluators can review the same dossier with **lenses**: `review.security.r1.json`, `review.tests.r1.json`, …

### 6.5 Gate and human decision

```sh
wfx reflect gate refund-export          # recommendation: ACCEPT, ACCEPT_WITH_RESERVATIONS, ITERATE, ESCALATE or RE-REVIEW
```

The gate takes the worst verdict across reviews, applies the iteration limit (`--max-iterations`, default 3) and detects lack of progress. Then **a person decides**:

```sh
wfx orch decide refund-export accept  --reason "All criteria met; security lens clean"
wfx orch decide refund-export iterate --reason "Quoting of commas is wrong (F-1)"
wfx orch decide refund-export escalate --reason "Requires a data-retention decision"
wfx orch decide refund-export stop --reason "Requirement withdrawn"
```

Deciding against the recommendation needs `--override`. If the change certificate has reservations, accept them explicitly with `wfx orch accept-reservations`.

### 6.6 Iterate (Optimizer + core change path)

On `iterate`:

```sh
wfx reflect seed refund-export          # open findings → reflection/change-seed.r1.{md,json}
wfx orch iterate refund-export          # opens iteration 2 from the seed
```

The seed is the input of the core's **change path** (impact, new plan revision, regression baseline, post-change run, certificate). The loop goes back through optimize → core chain → evaluate → decide.

### 6.7 Learn (Memory Bank update)

On `accept`, the **Optimizer** turns the reviews' learnings into a Memory Bank proposal:

```sh
wfx reflect learn refund-export                         # draft proposal from the learnings
# or a manual one:
wfx mb propose refund-export --ops ops.json --rationale "Record the CSV quoting decision"
wfx mb approve WORKFLOW_HANDOFFS/refund-export/context/proposals/kb-proposal.p1.json   # HUMAN
wfx mb apply   WORKFLOW_HANDOFFS/refund-export/context/proposals/kb-proposal.p1.approved.json --apply
wfx orch kb-update refund-export applied --reason "ADR-0002 added"
```

Proposals use optimistic concurrency: if an entry changed since the proposal was written, `apply` refuses (`--rebase` after checking). Applied entries are backed up and rolled back automatically if the result fails lint.

### 6.8 Close

```sh
wfx orch close refund-export --outcome accepted --reason "Released in 4.2"
```

Outcomes: `accepted`, `stopped`, `escalated`. Commit the task folder: it is the complete audit record of the change.

A real recorded run of this whole sequence (two iterations, one defect found and fixed, one ADR recorded) is in [agent-loop/INTEGRATED_LOOP_EXAMPLE.md](../agent-loop/INTEGRATED_LOOP_EXAMPLE.md), with its files in `agent-loop/examples/demo-project/`.

## 7. Human gates

| Gate | Command | Records |
| --- | --- | --- |
| Approve a plan revision | `wf approve WORKFLOW_HANDOFFS/<slug>/plan.r<N>.json` | approver, statement, digest of the reviewed plan |
| Decide after the review | `wfx orch decide <slug> accept\|iterate\|escalate\|stop --reason "…"` | event with actor, outcome, reason, gate recommendation |
| Accept certificate reservations | `wfx orch accept-reservations <slug> --reason "…"` | event |
| Approve a Memory Bank change | `wfx mb approve <proposal> --statement "…"` | approved snapshot bound to the proposal's content |
| Write the managed block of `project-context.md` | `wfx mb context --apply` | the block itself (reviewable diff) |
| Close the loop | `wfx orch close <slug> --outcome … --reason "…"` | event |

Agents are instructed never to run these commands. agent-workflow's optional guard hook denies `wf approve`; to enforce the `wfx` gates the same way, add a hook of your own that denies those command lines (see the integration guide, "Hooks"). Set `WFX_APPROVER` (or `--actor` / `--approver`) so records carry a name meaningful to your organisation, and `--source-ref` to link the ticket or meeting where a decision was taken.

## 8. Files produced

```text
memory-bank/                                  governed knowledge (committed)
  00-index.md  index.json                     generated index
  project-brief.md  architecture.md  conventions.md  tech-stack.md  safety.md  verification.md  ...
  decisions/ADR-0001-....md                   architecture decision records
project-context.md                            contains the managed Memory Bank block
WORKFLOW_HANDOFFS/<slug>/
  brief.rN.json  prompt.rN.json  plan.rN.json  plan.rN.approved.json  report.<step>.rN.json   (core)
  context/kb-pack.rN.{md,json}                frozen Memory Bank context
  context/proposals/kb-proposal.pN[.approved].json  kb-applied.pN.json
  orchestration/request.rN.{md,json}          optimized request packet
  orchestration/events/0001-loop-opened.json  human decisions and loop boundaries
  reflection/dossier.rN.{md,json}             what the Evaluator read
  reflection/review[.<lens>].rN.json          what the Evaluator wrote
  reflection/change-seed.rN.{md,json}         input of the next iteration
  evidence/                                   check evidence (core)
```

Never edit or delete an indexed file: `wf validate --check-files` would report `Stale artifact` or `Missing artifact`. Create a new revision instead.

## 9. Using only part of the stack

| You want | Install | Use |
| --- | --- | --- |
| Only the approved, verified step-by-step process | the core | `wf` (see the core user guide) |
| Governed project knowledge for the agents | core + `memory-bank` skill, Memory Keeper agent, `wfx` | `wfx mb …`, then index the pack in your briefs |
| A review gate on tasks already delivered by the core | core + `reflection-loop` skill, Evaluator and Optimizer, `wfx` | `wfx reflect dossier|gate|seed|learn` |
| The whole governed loop | everything | `wfx orch …` |

## 10. Working as a team

- **One loop owner per task** at a time runs the `orch` commands; anyone may read, review or propose.
- **Commit after each step** before handing over; the next person runs `wfx orch next <slug>` and gets the same position and text.
- **Concurrency**: files are create-only; two people creating the same revision get the next free number or a merge conflict, never silent loss.
- **Parallel reviews**: several Evaluators with different lenses on the same dossier; the gate takes the worst verdict.
- **Portfolio knowledge**: decisions that bind several projects can live in a shared Memory Bank read with `--extra-kb portfolio=<path>`; the pack copies what it needs so envelopes never point outside the workspace.
- **Identity**: approvals record a name, they do not authenticate it. Protect `memory-bank/**` and `WORKFLOW_HANDOFFS/*/plan.*.approved.json` with code owners and branch protection.

More in [ENTERPRISE_ADOPTION.md](./ENTERPRISE_ADOPTION.md).

## 11. Command reference

Run any command with `-h` for all options. Exit codes for both tools: `0` ok, `1` findings or failed verification, `2` blocked or usage error.

### Core (`wf`)

| Group | Commands |
| --- | --- |
| Install engine | `detect`, `adopt`, `upgrade`, `adopt-task`, `rollback`, `uninstall`, `doctor` |
| Task artifacts | `new`, `migrate`, `validate` |
| Approval (human) | `approve` |
| Step flow (Executor) | `step start`, `check`, `report`, `step finish`, `step status` |
| Orientation | `status`, `next` |
| Change assurance | `replan`, `run-suite` (+ `certify_change.py`) |
| Harness | `hooks`, `render-agents` |
| Maintenance | `selftest`, `manifest`, `version` |

### Extensions (`wfx`)

| Group | Command | Purpose |
| --- | --- | --- |
| General | `doctor` | environment and installation check |
| | `validate <file>...` | validate wfx sidecars against their contracts |
| | `render-agents --harness copilot` | agent files for the Copilot harness |
| Memory Bank | `mb init` | create entry templates (never overwrites) |
| | `mb lint` | check entries (front matter, ids, facts, size, secrets, index freshness) |
| | `mb index [--apply]` | regenerate `index.json` and `00-index.md` |
| | `mb pack <slug>` | freeze the relevant context for a task (`--query`, `--tag`, `--path`, `--include`, `--extra-kb`, `--lean`, `--budget`) |
| | `mb drift <slug>` | compare a task's pack with the live Memory Bank (exit 1 when stale) |
| | `mb context [--apply]` | managed block of `project-context.md` (apply: human) |
| | `mb propose <slug> --ops F --rationale R` | create-only change proposal |
| | `mb approve <proposal>` | **human**: approve exactly this proposal |
| | `mb apply <approved> [--apply] [--rebase]` | apply an approved proposal |
| Reflection | `reflect dossier <slug>` | build the review dossier |
| | `reflect gate <slug>` | recommendation after the reviews (exit 0 only for ACCEPT*) |
| | `reflect seed <slug>` | open findings → change seed |
| | `reflect learn <slug>` | learnings → Memory Bank proposal |
| Orchestrator | `orch init <slug> --request …` | open the loop, freeze the context |
| | `orch optimize <slug> …` | build the optimized request packet |
| | `orch status <slug>` / `orch next <slug>` | position / who acts next with the exact text |
| | `orch decide <slug> <outcome> --reason …` | **human**: record the decision |
| | `orch iterate <slug>` | start the next iteration from the seed |
| | `orch accept-reservations <slug>` | **human**: accept certificate reservations |
| | `orch kb-update <slug> applied\|rejected\|deferred` | record the Memory Bank outcome |
| | `orch close <slug> --outcome … --reason …` | **human**: close the loop |

## 12. Troubleshooting

| Symptom | Cause | Action |
| --- | --- | --- |
| `wf validate` reports `Stale artifact` on a pack, request or seed | the file changed after it was indexed (often git line-ending conversion) | restore it; add `WORKFLOW_HANDOFFS/** text eol=lf` to `.gitattributes`; or create new revisions |
| `wf validate` reports `Missing artifact` | an indexed file was deleted | restore it from version control |
| `wfx doctor`: `wf.py` not found | the core is not in the project's skills folders nor next to `agent-loop/` | pass `--wf PATH` or set `WF_PY` |
| `wfx doctor`: agent-workflow version rejected | core major version other than 2 | use a matching release of this stack |
| `wfx doctor` / `wf validate`: jsonschema missing | dependency not installed | `python -m pip install -r agent-loop/requirements.txt` |
| `wf render-agents --harness copilot`: unknown agent | the extensions' agents are in the folder it renders | render the core agents and the extension agents separately (`wfx render-agents`) |
| `wfx orch next` asks for `context` again | a new iteration, or no pack was frozen | `wfx mb pack <slug> --query "…"` |
| `wfx mb apply`: file changed since the proposal | concurrent edit of the entry | new proposal, or `--rebase` after checking |
| Gate says `RE-REVIEW` | delivery changed after the dossier, or a review is invalid | new dossier and review |
| `orch optimize` fails a quality check | the input breaks a rule (for example secrets) | fix the input; do not publish with `--force` |

## 13. FAQ

**Is this production-ready?**
No. It is **alpha**: the automated tests pass, but the stack has not been used on real enterprise projects at scale. Pilot it first ([ALPHA_STATUS.md](./ALPHA_STATUS.md)).

**Does it send code or data anywhere?**
No. The tools only read and write files in your workspace and run `wf.py` as a child process. What your AI tool sends to its model provider is governed by that tool and your contract with the provider.

**Which AI tools are supported?**
Any tool that loads custom agents, instructions and skills from repository folders. The shipped agent files use the local harness; Copilot rendering is built in; other harnesses need the `tools:` list adapted by hand.

**Can agents approve or decide on their own?**
No. Approvals, decisions, Memory Bank approvals and closing are human-only by rule; optional hooks can enforce it at tool level. Note that the tools record names, they do not authenticate people.

**Does the Memory Bank replace documentation or a wiki?**
No. It is a compact, reviewable subset of knowledge that agents need on every task (architecture, conventions, safety rules, verification commands, decisions). Link to the full documentation from it.

**Can I upgrade agent-workflow without breaking the extensions?**
The extensions depend only on the core's public command line. After upgrading, run `wfx doctor` and the extension tests; the integration test shows exactly what moved, if anything.

**How do I remove it?**
Core: `wf uninstall --apply`. Extensions: delete the four agent files, three instruction files and four skill folders. Keep `memory-bank/` and the task folders: they are your knowledge and your audit trail.
