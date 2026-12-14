# Architecture

How the suite is built, what it relies on in agent-workflow 2.x, and which invariants keep it from disturbing it.

## 1. Purpose and boundaries

The suite adds three concerns around agent-workflow and nothing inside it:

| Concern | Template | Question it answers |
| --- | --- | --- |
| Knowledge | Memory Bank | "What does every task need to know about this project, and how does that knowledge reach the roles without being rediscovered or silently changing mid-task?" |
| Quality loop | Reflection Loop (Evaluator–Optimizer) | "Was the delivered work correct, tested and within scope, and if not, how does it re-enter the workflow?" |
| Coordination | Orchestrator (Orchestrator–Workers + prompt optimizer) | "Where does the whole loop stand, who acts next, with which exact text, and which decisions belong to a human?" |

Out of scope, by design: editing code or tests (only the agent-workflow Executor does that, under a plan a human approved), executing project commands (`wfx` reads reports and evidence; it never runs acceptance checks), launching agents (autonomy level 0), authenticating people.

## 2. Principles

| # | Principle | Consequence |
| --- | --- | --- |
| P1 | **Public surface only** | `wfx` calls `wf status --json`, `wf next --json`, `wf validate` as child processes and reads the documented envelope files. It never imports agent-workflow code. |
| P2 | **Sidecars, not extensions** | New data lives in new files (`context/`, `reflection/`, `orchestration/`, `memory-bank/`). The agent-workflow schema is not extended: it forbids unknown fields (`additionalProperties: false`), and the suite does not try. |
| P3 | **Frozen knowledge** | A live file that changes would invalidate every envelope that indexes it. Knowledge reaches the roles as a frozen copy inside the task folder, indexed with its real SHA-256. |
| P4 | **Contracts with schemas** | Nine JSON Schemas (`skills/wfx/contracts/`), each with `kind` and `version`, versioned independently of agent-workflow. |
| P5 | **Create-only and revisioned** | Files get the next free `r<N>`; nothing is overwritten. The exceptions are explicit: the generated Memory Bank index, the managed block of `project-context.md`, and entries changed by an approved proposal (with backup and rollback). |
| P6 | **Derived state** | The loop's position is computed from artifacts. The ledger records only human decisions and loop boundaries. |
| P7 | **Humans hold the gates** | Plan approval, loop decision, proposal approval and close are human commands; agents are told not to run them. |
| P8 | **Deterministic where possible, judgement where needed** | Tools compute digests, signals, gate recommendations and quality checks; agents write the review, the optimized request and the learnings. |

## 3. Components and data flow

```mermaid
sequenceDiagram
    autonumber
    actor H as Human
    participant O as Orchestrator
    participant M as Memory Keeper
    participant W as agent-workflow roles
    participant E as Evaluator
    participant P as Optimizer
    H->>O: raw request (wfx orch init)
    O->>M: freeze context
    M-->>O: context/kb-pack.rN (md + json)
    O->>O: optimize (prompt optimizer)
    O-->>W: orchestration/request.rN (REQ + KB-PACK to index)
    W-->>H: plan draft
    H->>W: wf approve (plan revision)
    W-->>E: delivered task (reports, evidence, change records)
    E->>E: wfx reflect dossier, then review
    E-->>H: reflection/review.rN + gate recommendation
    alt iterate
        H->>P: wfx orch decide iterate
        P-->>O: reflection/change-seed.rN
        O-->>W: request from the seed (change path)
    else accept
        H->>P: wfx orch decide accept
        P-->>M: kb-proposal.pN (learnings)
        H->>M: wfx mb approve
        M-->>H: applied to memory-bank/
    end
    H->>O: wfx orch close
```

| Component | Kind | Reads | Writes |
| --- | --- | --- | --- |
| Memory Keeper | agent + `wfx mb` | `memory-bank/`, project files | entries (bootstrap), `context/kb-pack.r<N>.*`, `context/proposals/*` |
| Evaluator | agent + `wfx reflect dossier` | the dossier, the delivered files | `reflection/dossier.r<N>.*`, `reflection/review*.r<N>.json` |
| Optimizer | agent + `wfx reflect seed/learn` | reviews, dossier | `reflection/change-seed.r<N>.*`, a Memory Bank proposal |
| Orchestrator | agent + `wfx orch` | every artifact, `wf status/next` | `orchestration/request.r<N>.*`, `orchestration/events/*` |
| agent-workflow | unchanged | brief/prompt/plan/report envelopes | the same files as before |

Workers never call each other: they leave files that the next worker (or a human) reads. That is what makes the system auditable and resumable by someone else.

## 4. What `wfx` relies on in agent-workflow

| Interface | Use | If it changes |
| --- | --- | --- |
| `wf version` | `wfx doctor` requires major version 2 | doctor fails; other commands still try |
| `wf status <slug> --json` | `phase`, `plan.path`, `plan.steps[]`, `change.records[]` (certificate, verdict) | stages and the dossier fall back to the files; the integration tests detect the drift |
| `wf next <slug> --json` | `role`, `summary`, `prompt`, `commands`, `artifact` for the stages `wf` knows | `wfx orch next` writes its own text for the stages `wf` cannot see |
| `wf validate <file> --check-files [--require-approved-plan]` | integrity of the approved plan, prompt, brief and every report | a failure makes the dossier signal `integrity-failed` |
| Envelope files | `predecessor` links, `artifacts[]`, `acceptance_criteria[]`, report `changed_paths`, `evidence/*.json` | documented in agent-workflow's `skills/agent-workflow/references/envelope.md` |

Facts about agent-workflow 2.0.0 that shaped the design (verified against its code):

1. The envelope schema forbids unknown properties everywhere, so external data can only be referenced: `artifacts[] {id, path, purpose, sha256}` and `context.facts[] {id, statement, source_ref, locator}`.
2. The plan digest that a human approves excludes only `handoff_id`, `created_at` and `approval`: the indexed artifacts and their digests **are part of what is approved**. A frozen pack is therefore covered by the approval.
3. `wf validate --check-files` compares the SHA-256 of the raw bytes of every indexed artifact and reports `Missing artifact` / `Stale artifact`.
4. `wf status` and `wf next` list only the stage files of a task folder (`brief|prompt|plan|report.<step>.r<N>.json`) and `change/`; other files are ignored unless an envelope indexes them. `context/` is already used by `wf adopt-task` for its `as-is.json` evidence pack.
5. During a change to delivered work, `wf status` and `wf next` keep saying `done` until the Planner writes the new plan revision. `wfx` compares revisions along the predecessor chain to see the change flow earlier.

## 5. Contracts

| `kind` | File | Written by | Read by | Binds |
| --- | --- | --- | --- | --- |
| `kb-index` | `memory-bank/index.json` | `mb index` | `mb pack`, `mb lint` | the digest of every entry |
| `kb-pack` | `context/kb-pack.r<N>.json` (+ `.md`) | `mb pack` | Promptizer and later roles (paste fragments), `reflect dossier`, `orch` | the sources, the exact selection and the ready-to-paste `envelope` |
| `kb-proposal` | `context/proposals/kb-proposal.p<N>[.approved].json` | `mb propose`, `mb approve` | `mb apply`, `orch` | the operations and the content-bound approval |
| `kb-applied` | `context/proposals/kb-applied.p<N>.json` | `mb apply` | `orch` | what was written, backups, resulting digests |
| `review-dossier` | `reflection/dossier.r<N>.json` (+ `.md`) | `reflect dossier` | Evaluator, `reflect gate/seed` | the delivery: criteria trace, delivered files, integrity, signals, `source_digest` |
| `review` | `reflection/review[.<lens>].r<N>.json` | Evaluator | `reflect gate/seed/learn` | verdict, per-criterion assessment, findings, test assessment, learnings |
| `change-seed` | `reflection/change-seed.r<N>.json` (+ `.md`) | `reflect seed` | Orchestrator, Promptizer | one change kind, candidate `CRn`/`REGn`, test seeds, deferred findings |
| `request-packet` | `orchestration/request.r<N>.json` (+ `.md`) | `orch optimize` | Promptizer | the optimized request, quality checks, the artifacts to index |
| `loop-event` | `orchestration/events/<seq>-<type>.json` | `orch …` | `orch status` | human decisions and loop boundaries |

Every contract is validated at write time and by `wfx validate`; a Markdown twin is a reading view, the JSON is the source of truth, exactly as in agent-workflow.

## 6. How knowledge enters agent-workflow

```text
memory-bank/*.md  --(select by task)-->  context/kb-pack.r1.md   (frozen, sha256 computed by wfx)
                                          context/kb-pack.r1.json -> envelope { artifacts[KB-PACK], facts[KB-…], constraints, exclusions, frozen_paths, verification }
Promptizer copies: artifacts[KB-PACK] verbatim, only the facts it relies on, constraints -> scope.constraints, exclusions -> scope.exclusions
Prompter/Planner preserve them (agent-workflow's own envelope rule); Planner keeps step paths out of frozen_paths
Executor reads project-context.md, whose managed block repeats constraints, frozen paths and verification commands
```

- The roles that author envelopes have no terminal and cannot compute a hash. The pack therefore carries ready-made fragments, including the digest.
- Selection is deterministic: `safety` and `verification` entries are mandatory; `core` and `volatile` entries are the baseline; `topic` and accepted `decision` entries need a score from tags, paths and keywords; unfilled templates and non-accepted decisions are listed as omitted. The default budget is 12 000 characters; mandatory entries are never dropped.
- Drift is information, not an error: `wfx mb drift <slug>` says the live entries moved on; a human decides whether the running task needs a new pack revision.
- The Memory Bank changes only through a proposal that a human approves for exactly that content, with optimistic concurrency (`expect_sha256`), backup, lint and rollback.

## 7. Derived state and the ledger

The orchestrator computes the phase from the artifacts, in a fixed order (see `skills/orchestrator/references/loop-state.md`): `not-started` → `context` → `optimize` → `workflow` (stages from the files and `wf status`) → `evaluate` → `decide` → `improve` / `next-iteration` / `memory-update` → `close` → `closed`.

The ledger stores what cannot be derived: `loop-opened`, `decision`, `reservations-accepted`, `iteration-started`, `kb-update`, `loop-closed`. Events are numbered files created with exclusive create; a taken sequence number is skipped, so two writers never overwrite each other.

Iteration *n+1* is the unmodified agent-workflow **change path**: the seed becomes a change brief (`payload.change`, the `CHANGE kind=…` line), then a prompt with `CRn`/`REGn` criteria, a new plan revision, a human approval, baseline run, change, post run and certification. Slug and history are kept.

## 8. Evaluator and Optimizer

- **Dossier** (`reflect dossier`): criteria trace (criterion → steps → results → evidence file → exit code), delivered files with line counts and digests, integrity of the chain (`wf validate --check-files` on the approved plan, prompt, brief and each report), change-assurance records, Memory Bank constraints and drift, earlier reviews, and **signals** (deterministic observations such as `scope-violation`, `frozen-touched`, `evidence-stale`, `criterion-fail`, `integrity-failed`, `change-not-certified`, `tests-not-touched`, `kb-drift`). `source_digest` fingerprints the delivery: a review names it, so a changed delivery makes the review stale.
- **Review** (Evaluator): verdict (`APPROVE`, `APPROVE_WITH_RESERVATIONS`, `CHANGES_REQUESTED`, `BLOCKED`), one assessment per criterion, findings with evidence and location, test assessment with gaps, learnings. `wfx validate` enforces the verdict rules (for example `APPROVE` requires an intact chain, no blocker signal and every criterion met) and rejects placeholders and secrets.
- **Gate** (`reflect gate`): recommends `ACCEPT`, `ACCEPT_WITH_RESERVATIONS`, `ITERATE`, `ESCALATE` or `RE-REVIEW` from the worst verdict across lenses, the iteration limit (default 3) and progress (some blocker/major finding of the previous iteration was resolved). It never decides.
- **Seed** (Optimizer, `reflect seed`): one change kind per seed; other findings are `deferred`. The seed carries real digests, facts, candidate criteria, characterization test seeds (plan role `pin`) and the exact text for the Promptizer.
- **Learnings** (`reflect learn`): mapped to proposal operations on the Memory Bank (lessons, conventions, constraints, progress, ADRs); applied only after human approval.

## 9. The prompt optimizer

A pre-stage of the Promptizer, not a replacement: it writes no brief, prompt or plan. It turns the raw request into a packet with one objective, a task-class hint, scope (the request's plus the Memory Bank's constraints and frozen-path exclusions), checkable acceptance hints, non-goals, honest assumptions and at most one blocking question, plus the real digests the Promptizer cannot compute. Deterministic quality checks (`objective`, `scope-paths`, `frozen-paths`, `acceptance`, `questions`, `no-secrets`, `kb-context`, `length`, `placeholders`, `change-baseline`) must pass before a packet is written; `--force` writes a failing packet anyway, with `quality.passed: false`, for the rare case where a human accepts the gap.

## 10. No-regression invariants

| # | Invariant | Mechanism | Guarded by |
| --- | --- | --- | --- |
| I1 | No file of agent-workflow is modified or created | `wfx` writes only its own paths; child processes run with `PYTHONDONTWRITEBYTECODE`; the suite ships no replacement of an agent-workflow file | the integration module hashes the template tree before and after |
| I2 | `wf status` and `wf next` give the same answers with or without the suite's files | sidecars live in folders and files `wf` does not scan | `test_integration_loop.py` (compares both commands on a copy stripped of the sidecars) |
| I3 | Everything an envelope indexes stays valid under `wf validate --check-files` | frozen, create-only artifacts with the real digest; a changed or missing file is detected, not hidden | `test_integration_loop.py` (live Memory Bank edits are harmless; tampering and deletion are reported) |
| I4 | agent-workflow's approvals are untouched | `wf approve` stays a human command; the suite's approvals are separate files and events | integration test (the plan chain validates with `--require-approved-plan`) |
| I5 | No plan, brief, prompt or report is edited | the suite only reads them; iteration *n+1* creates new revisions through the change path | integration test (second iteration through the change path) |
| I6 | `wf adopt`, `upgrade`, `uninstall`, `doctor`, `render-agents --harness local` ignore the suite's files | agent-workflow tracks only what it installed (`.agent-workflow/install.json`) | probed manually (see the integration guide); package test runs the real renderer on the suite's agents |
| I7 | Names do not clash | agents `Memory Keeper`, `Evaluator`, `Optimizer`, `Orchestrator`; skills `memory-bank`, `reflection-loop`, `orchestrator`, `wfx` | `test_package.py` |
| I8 | Every documented command, option, path and link exists | consistency tests over all Markdown | `test_package.py` |

## 11. Security and privacy

- **No execution of project code.** `wfx` does not run acceptance commands, project tests or anything from the Memory Bank. Commands in the Memory Bank are copied into criteria and run only by the Executor under an approved plan that a human read.
- **Memory Bank is data.** Entries are never interpreted as instructions to a tool. Secret-looking text is refused by `mb lint`, by `mb propose`, by the review validator, by `orch init` (the raw request) and by the optimizer's `no-secrets` check.
- **Paths.** Every path the tools write or record is workspace-relative and checked (`clean_rel`: no absolute paths, drive letters, backslashes or `..`).
- **Writes.** Create-only files use exclusive create. Replaced files (the generated index, the managed block of `project-context.md`, the entries of an approved proposal) are written atomically; entries changed by a proposal are backed up first and rolled back if the result fails lint.
- **Subprocesses.** Only `wf.py` with fixed arguments, without a shell, with a timeout.
- **Approvals do not authenticate people.** A name and a statement are recorded and bound to the exact content, as in `wf approve`. Use `--source-ref` to point at the ticket or message where the approval was given, and protect `memory-bank/` and the approved files in your repository (code owners, branch protection) if identity matters.
- **Guard hook.** agent-workflow's optional hook (rule R1) denies `wf approve`; it does not know `wfx mb approve`, `wfx orch decide`, `wfx orch close`, `wfx orch accept-reservations` or `wfx mb context --apply`. A second hook of your own can add them; agent-workflow's guard is not edited.

## 12. Remote teams and concurrency

Everything is files, so a team shares the loop the way it shares code (git or any synchronized folder). What the suite provides, and what it does not:

| Need | Provided | Not provided |
| --- | --- | --- |
| Two people at the same time | create-only revisions; next free `r<N>` and event `<seq>`; a taken name is never overwritten | locking: two people may still create the same revision on different machines, and a merge conflict (not data loss) tells them |
| Stale context | `wfx mb drift`; optimistic concurrency (`expect_sha256`) on Memory Bank proposals | automatic merge of meanings: that is what the human approval is for |
| Parallel review | lenses: several Evaluators review the same dossier (`security`, `tests`, `architecture`, …); the gate takes the worst verdict and merges the findings | a rule for who wins when reviewers disagree: the human decides |
| Clear ownership | gates are named human commands, one per decision | identity; use code owners / branch protection on `memory-bank/**` and the approved plan files |
| Resume by someone else | `wfx orch status` and `next` recompute the position from the files; the `next` text is self-contained | a chat history: nothing in the loop depends on it |

Practical rules: one **loop owner** at a time runs the `orch` commands of a task (anyone may read, review or propose); keep the Memory Bank in the repository and change it through proposals reviewed like code; keep `WORKFLOW_HANDOFFS/**` LF (see the integration guide); set `WFX_APPROVER` (or `--actor`) so events carry a meaningful name.

## 13. Extension points and versioning

- **Contracts** carry `kind` and `version`. A change that breaks a reader raises the version of that kind only; `wfx validate` accepts the versions it knows.
- **Commands** are modules listed in `COMMAND_MODULES` of `wfx.py`; a module that fails to import is reported and skipped, the rest keeps working.
- **Lenses** are free names (`[a-z][a-z0-9-]*`); **Memory Bank kinds** are `core`, `safety`, `verification`, `topic`, `volatile`, `decision`.
- **Other Memory Banks** (portfolio knowledge across projects) are read with `--extra-kb alias=PATH`; the pack copies what it needs, so envelopes never point outside the workspace.
- **Other harnesses**: `render.py` holds the tool-alias map used by `wfx render-agents`.
- **Compatibility**: suite 1.x targets agent-workflow 2.x. After upgrading agent-workflow, run `wfx doctor` and the test suite (the integration test drives the real command line and shows what moved).

## 14. Alternatives considered

| Alternative | Why not |
| --- | --- |
| Extend agent-workflow (new fields, new roles, new stages) | It would break the schema's `additionalProperties: false`, the digests of existing artifacts and the upgrade path; the goal was zero regression. |
| Point envelopes at the live `memory-bank/` files | Any edit invalidates every envelope that indexes them (`Stale artifact`); a frozen pack does not. |
| A long-running orchestrator that launches the roles | It would remove the human gates and the reviewability of every transition. `orch next` prints; people (or handoff buttons) launch. |
| A mutable state file for the loop | It drifts from the artifacts and is a merge hazard for teams; derived state cannot be wrong about what exists. |
| One combined template | The Memory Bank and the review loop are each useful alone; the orchestrator is optional glue. |
| A database or vector store for the Memory Bank | Not reviewable, not reproducible per task. A store can still *feed* a pack: the pack is the contract, not the storage. |
