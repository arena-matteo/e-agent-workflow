# Integrated loop example

A real run of the whole loop — Memory Bank → agent-workflow → Evaluator–Optimizer, orchestrated — stored in `examples/demo-project/` and replayed by `skills/wfx/tests/test_integration_loop.py` against the real `wf` 2.0.0. Every command and output below is copied from that run.

**What is real and what is played.** Everything `wf` and `wfx` wrote is real tool output. The files that language-model roles would author — the brief, prompt, plan, step reports and the review — are written by the test fixture as deterministic stand-ins, so the run needs no model. In real use the Promptizer, Prompter, Planner, Executor and Evaluator write them; the contracts and gates around them are the same.

**The story.** A tiny Python project. Task `demo`: *"Add a CSV export function with a unit test to the demo exporter"*. Iteration 1 delivers `to_csv`; the review finds that values containing commas are not quoted; iteration 2 fixes it through the agent-workflow change path; the loop is accepted, the lesson and a decision go into the Memory Bank, and the loop is closed.

## 0. Memory Bank

```text
python skills/wfx/wfx.py mb init --project-name Demo        # 9 entry templates, never overwrites
#   safety.md, verification.md and architecture.md are filled; the other six stay templates
python skills/wfx/wfx.py mb index --apply                   # index digest over 9 entries
python skills/wfx/wfx.py mb context --apply                 # human: managed block in project-context.md
```

`memory-bank/safety.md` holds the constraint `[SAFE-1] Standard library only.` and the frozen path `src/core.py`; `verification.md` holds `[VER-1] Unit tests: python -m unittest discover -s tests -> exit code 0`. `project-context.md` now carries the managed block that the Executor reads.

## 1. Open the loop

```text
python skills/wfx/wfx.py orch init demo --request "Add a CSV export function with a unit test to the demo exporter"
Opened the loop of demo (event 0001).
Froze the Memory Bank context: WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.md (3 fact(s)).
  warning: 6 unfilled template entries left out of the pack: active-context, conventions, glossary, progress, project-brief, tech-stack
```

The pack is frozen in the task folder. Its JSON (`kb-pack.r1.json`, `envelope`) holds what the Promptizer pastes:

```json
"artifacts": [{"id": "KB-PACK", "path": "WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.md", "purpose": "Frozen Memory Bank context for this task (pack r1)", "sha256": "<64 hex digits>"}],
"facts": [{"id": "KB-SAFE-1", "statement": "Standard library only.", "source_ref": "KB-PACK", "locator": "line 20 (Safety and preservation > Constraints)"}, …],
"constraints": ["SAFE-1: Standard library only."],
"exclusions": ["Do not modify the frozen path src/core.py (Memory Bank safety entry)"],
"frozen_paths": ["src/core.py"],
"verification": [{"id": "VER-1", "command": "python -m unittest discover -s tests", "expected_result": "exit code 0", …}]
```

## 2. Optimize the request (the integrated promptizer)

`python skills/wfx/wfx.py orch next demo` says: phase `optimize`, worker Orchestrator, with the text to paste. The Orchestrator turns the raw request into one objective, scope, checkable acceptance hints:

```text
python skills/wfx/wfx.py orch optimize demo --objective "Add a to_csv function to src/exporter.py with a unit test" \
    --allow src --allow tests --task-class small_change \
    --accept "python -m unittest discover -s tests => exit code 0"
Created WORKFLOW_HANDOFFS/demo/orchestration/request.r1.md (+ .json); quality passed.
  ok   objective: one line of 8-400 characters stating the single outcome
  ok   frozen-paths: no allowed path is inside a frozen path (src contains frozen paths: keep step paths away from them)
  ok   acceptance: at least one acceptance hint with a runnable check or an observable result
  ok   kb-context: a Memory Bank context pack exists for this iteration
  …
```

The packet adds what the user did not have to remember: the exclusion for `src/core.py`, the `SAFE-1` constraint, the `KB-PACK` artifact with its real digest — and prints the paste-ready prompt for the Promptizer ("Index these as artifacts exactly as given (they carry real digests): REQ = …, KB-PACK = …").

## 3. The agent-workflow chain (unchanged)

`orch next` passes through `wf next`: Promptizer → Prompter → Planner → **human approves the plan** (`wf approve`, own terminal) → Executor. The brief indexes the two artifacts exactly as the packet gave them:

```json
{"id": "REQ",     "path": "WORKFLOW_HANDOFFS/demo/orchestration/request.r1.md", "purpose": "Optimized request for the Promptizer (r1, iteration 1)", "sha256": "<64 hex digits>"},
{"id": "KB-PACK", "path": "WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.md",        "purpose": "Frozen Memory Bank context for this task (pack r1)",     "sha256": "<64 hex digits>"}
```

so `wf validate --check-files` verifies them like any other artifact, and the digest the human approved on `plan.r1.json` covers the context the plan was built on. Two steps run: `src/exporter.py` (criterion AC1) and `tests/test_exporter.py` (AC2); both PASS.

## 4. Evaluate

```text
python skills/wfx/wfx.py reflect dossier demo
Created WORKFLOW_HANDOFFS/demo/reflection/dossier.r1.json (+ .md): 2 criteria, 2 delivered file(s), 0 signal(s), integrity ok.
```

`dossier.r1.md` is what the Evaluator reads: objective, the approved plan and its digest, "Artifact integrity: all 5 validated with `wf validate --check-files`", the Memory Bank pack and its drift state, a trace matrix (criterion → steps → status → evidence exit code), the delivered files with line counts and digests, and the Memory Bank constraints to enforce. The Evaluator reads `src/exporter.py` and writes `review.r1.json`: verdict `CHANGES_REQUESTED`, both criteria `MET`, one **major** finding (*to_csv does not quote values that contain commas*) with its location, evidence and a verification command, and two learnings (a lesson and a decision).

```text
python skills/wfx/wfx.py validate WORKFLOW_HANDOFFS/demo/reflection/review.r1.json
VALID WORKFLOW_HANDOFFS/demo/reflection/review.r1.json (review)

python skills/wfx/wfx.py reflect gate demo
Gate for demo: ITERATE
  - 0 blocker and 1 major finding(s) are open: send the seed through the change path
  iteration 1 of 3, verdict CHANGES_REQUESTED, open 1 major
The gate only recommends: a human records the decision with `wfx orch decide`.
```

## 5. Decide, seed, iterate

```text
python skills/wfx/wfx.py orch decide demo iterate --reason "fix the quoting"
Recorded decision 0002: iterate (iteration 1). Next: `wfx orch next demo`

python skills/wfx/wfx.py reflect seed demo
Created WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json (+ .md): change kind fix, 1 change criteria, 2 regression candidate(s), 1 test seed(s).

python skills/wfx/wfx.py orch iterate demo
Started iteration 2. Next: `wfx orch next demo` (refresh the Memory Bank pack, then optimize from the seed).
```

The seed (`change-seed.r1.md`) is the input of agent-workflow's change path and nothing more: kind `fix`, the baseline plan, candidate criteria — `CR1` *"Finding F1 is resolved: to_csv does not quote values that contain commas"* with the finding's verification command, `REG1`/`REG2` from the Memory Bank verification suite and the original criterion AC1 — a test seed for the missing comma test, and the exact text for the Promptizer.

Iteration 2 starts again at the Memory Bank (`orch next` → `context`):

```text
python skills/wfx/wfx.py mb pack demo --query "csv quoting exporter"        # kb-pack.r2
python skills/wfx/wfx.py orch optimize demo --from-seed WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json
Created WORKFLOW_HANDOFFS/demo/orchestration/request.r2.md (+ .json); quality passed.
  …
  ok   change-baseline: the baseline plan WORKFLOW_HANDOFFS/demo/plan.r1.approved.json exists
```

The Promptizer receives: *"this is a CHANGE to delivered work (kind=fix), not a new task … begin payload.summary with `CHANGE kind=fix task=demo baseline_plan=… rev=1` …"*. From here it is the unmodified agent-workflow change path: `brief.r2.json` with `payload.change`, `prompt.r2.json` with the change and non-regression criteria, `plan.r2.json` with a third step, **a human approves `plan.r2.json`**, the Executor runs step 3 (the fix). `plan.r1.approved.json` and the reports of iteration 1 are never edited.

## 6. Evaluate again, accept

A new dossier (`dossier.r2.json`, 3 criteria) and `review.r2.json`: `APPROVE`, `F1` recorded as resolved in `previous_findings`.

```text
python skills/wfx/wfx.py reflect gate demo
Gate for demo: ACCEPT
  - every criterion is met and no blocker or major finding is open
  iteration 2 of 3, verdict APPROVE, open nothing; resolved since the last iteration: 1

python skills/wfx/wfx.py orch decide demo accept --reason "all criteria met"
Recorded decision 0004: accept (iteration 2). Next: `wfx orch next demo`
```

## 7. The Memory Bank learns

```text
python skills/wfx/wfx.py reflect learn demo
Created WORKFLOW_HANDOFFS/demo/context/proposals/kb-proposal.p1.json with 2 operation(s). A human reviews it: wfx mb approve … --statement "..."
```

`wfx mb approve` prints both operations in full — a new `[CONV-3]` lesson in `conventions.md` and a new `decisions/ADR-0001-use-rfc-4180-quoting-for-every-csv.md` (status `proposed`) — with the digest. The human confirms with the first 8 characters of it and a statement, then:

```text
python skills/wfx/wfx.py mb apply WORKFLOW_HANDOFFS/demo/context/proposals/kb-proposal.p1.json            # dry run: prints the diff
python skills/wfx/wfx.py mb apply WORKFLOW_HANDOFFS/demo/context/proposals/kb-proposal.p1.json --apply
Applied demo.kbp1: conventions.md, decisions/ADR-0001-use-rfc-4180-quoting-for-every-csv.md. Record: WORKFLOW_HANDOFFS/demo/context/proposals/kb-applied.p1.json
```

The previous `conventions.md` is in `memory-bank/.history/demo.kbp1/`. The ADR still has `<FILL>` sections: a person completes and accepts it later, and only then does it enter future packs (non-accepted decisions are never packed).

## 8. Close

```text
python skills/wfx/wfx.py orch close demo --outcome accepted --reason "delivered and evaluated"
Closed the loop of demo (accepted).
```

The ledger is five small files: `loop-opened`, `decision` (iterate), `iteration-started`, `decision` (accept), `loop-closed` — what a person decided and when. Everything else about the loop's position is derived from the artifacts.

## The 25 steps `orch next` walked

| # | Phase / stage | Worker | # | Phase / stage | Worker |
| --- | --- | --- | --- | --- | --- |
| 1 | optimize | Orchestrator | 14 | workflow / change-brief-needed | Promptizer |
| 2 | workflow / brief-needed | Promptizer | 15 | workflow / change-prompt-needed | Prompter |
| 3 | workflow / prompt-needed | Prompter | 16 | workflow / change-plan-needed | Planner |
| 4 | workflow / plan-needed | Planner | 17 | workflow / plan-review | HUMAN |
| 5 | workflow / plan-review | HUMAN | 18 | workflow / execute | Executor |
| 6 | workflow / execute | Executor | 19 | evaluate / dossier | Evaluator |
| 7 | evaluate / dossier | Evaluator | 20 | decide / ACCEPT | HUMAN |
| 8 | evaluate / review | Evaluator | 21 | memory-update / propose | Memory Keeper |
| 9 | decide / ITERATE | HUMAN | 22 | memory-update / approve | HUMAN |
| 10 | improve / iterate | Optimizer | 23 | memory-update / apply | Memory Keeper |
| 11 | next-iteration | HUMAN | 24 | close / accept | HUMAN |
| 12 | context | Memory Keeper | 25 | closed | none |
| 13 | optimize | Orchestrator | | | |

## Where everything is

| Path (`examples/demo-project/`) | Written by |
| --- | --- |
| `memory-bank/*.md`, `index.json` | people / `mb init`, `mb index`; `conventions.md` and `decisions/ADR-0001-…` by the approved proposal (`mb apply`) |
| `project-context.md` | `mb context --apply` |
| `WORKFLOW_HANDOFFS/demo/context/` | `mb pack` (`kb-pack.r1`, `r2`), `reflect learn`, `mb approve`, `mb apply` (`proposals/`) |
| `WORKFLOW_HANDOFFS/demo/orchestration/` | `orch optimize` (`request.r1`, `r2`), `orch init/decide/iterate/close` (`events/`) |
| `WORKFLOW_HANDOFFS/demo/reflection/` | `reflect dossier`, the Evaluator (`review.r1`, `r2`), `reflect seed` |
| `WORKFLOW_HANDOFFS/demo/brief.r*.json`, `prompt.r*.json`, `plan.r*[.approved].json`, `report.*`, `evidence/` | agent-workflow roles and `wf` (played by the fixture here) |

## Check it yourself

From the root of the suite, with the path of agent-workflow's `wf.py` (`<wf.py>`):

```text
python <wf.py> validate WORKFLOW_HANDOFFS/demo/plan.r2.approved.json --check-files --require-approved-plan --root examples/demo-project
python skills/wfx/wfx.py orch status demo --root examples/demo-project
python skills/wfx/wfx.py validate WORKFLOW_HANDOFFS/demo/reflection/review.r2.json --root examples/demo-project
```

`test_package.py` does exactly this for every file of the example on every run. What to notice:

1. The briefs index `REQ` and `KB-PACK` with the digests the tools computed; the roles never had to hash anything.
2. `kb-pack.r1` stays valid after the Memory Bank changed (iteration 2 got its own `kb-pack.r2`): packs are frozen.
3. `plan.r1.approved.json` is byte-identical to what the human approved; iteration 2 only added `plan.r2*` files.
4. The Memory Bank changed once, through a proposal a person approved for exactly that content.
5. Nothing in the example needed a change to agent-workflow.
