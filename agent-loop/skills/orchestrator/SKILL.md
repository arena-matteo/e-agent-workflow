---
name: orchestrator
description: Orchestrator–Workers coordination of Memory Bank -> agent-workflow -> Evaluator/Optimizer, with an integrated prompt optimizer. Use to open a loop, optimize a raw request for the agent-workflow Promptizer, find out who acts next with the exact text, and record the human decisions that close or iterate the loop.
---

# Orchestrator (Orchestrator–Workers)

One entry point for the whole loop. The orchestrator **delegates and checks, it does not do**: workers do the work, humans hold every gate, and the state is derived from the artifacts the workers already leave.

```
                       ┌──────────────────────── Orchestrator ────────────────────────┐
 raw request ─► init ─►│ context ─► optimize ─► workflow ─► evaluate ─► decide ─► …   │─► close
                       └──────┬───────────┬──────────┬───────────┬──────────┬─────────┘
                              ▼           ▼          ▼           ▼          ▼
                       Memory Keeper   (prompt    Promptizer  Evaluator   HUMAN
                       pack/propose   optimizer)  Prompter    Optimizer   decides
                                                  Planner     (seed)
                                                  Executor
```

## Workers and contracts

| Worker | Template / tool | Produces | The orchestrator reads |
| --- | --- | --- | --- |
| Memory Keeper | `skills/memory-bank` | `context/kb-pack.r<N>.md/.json`, `context/proposals/*` | pack revision, drift, proposal states |
| Prompt optimizer (inside the orchestrator) | `references/prompt-optimizer.md`, `wfx orch optimize` | `orchestration/request.r<N>.md/.json` | quality checks |
| Promptizer → Prompter → Planner → Executor | agent-workflow 2.x (unchanged) | `brief`, `prompt`, `plan`, `report` envelopes | `wf status --json`, `wf next --json`, the files' revisions and predecessor links |
| Evaluator | `skills/reflection-loop` | `reflection/dossier.r<N>.*`, `reflection/review*.r<N>.json` | gate recommendation |
| Optimizer | `skills/reflection-loop` | `reflection/change-seed.r<N>.*`, a Memory Bank proposal | seed freshness |
| Human | — | `wf approve`, `orch decide`, `mb approve`, `orch close` | events |

Each contract is a file with a schema (`skills/wfx/contracts/`): workers never call each other, they leave files.

## Phases (derived — `wfx orch status <slug>`)

| Phase | Meaning | Next worker | Leaves |
| --- | --- | --- | --- |
| `not-started` | no `loop-opened` event | HUMAN: `orch init` | event |
| `context` | a Memory Bank exists but this iteration has no pack | Memory Keeper | pack |
| `optimize` | no optimized request for this iteration | Orchestrator | request |
| `workflow` | the agent-workflow chain is running (`brief-needed`, `prompt-needed`, `plan-needed`, `plan-review`, `execute`, `certify`, `reservations`, `change-brief-needed`, `change-prompt-needed`, `change-plan-needed`, …) | the role `wfx orch next` names | agent-workflow artifacts |
| `evaluate` | delivered: `dossier` (build it) then `review` (write it) | Evaluator | dossier, review |
| `decide` | a validated review exists; the gate has a recommendation | HUMAN | decision event |
| `improve` | decided `iterate`, no fresh seed | Optimizer | seed |
| `next-iteration` | seed ready | HUMAN/Orchestrator: `orch iterate` | event |
| `memory-update` | decided `accept`, learnings need a proposal (`propose`), approval (`approve`) or application (`apply`) | Memory Keeper / HUMAN | proposal, record |
| `close` | decided; ready to close | HUMAN: `orch close` | event |
| `closed` | loop closed | none | — |

Iteration n+1 starts with `orch iterate`: it records `iteration-started` (with the baseline plan revision) and the phases restart at `context` (a new pack revision is required because the Memory Bank may have changed) → `optimize` (from the seed) → `workflow` (the change path) → `evaluate`.

## The single command

```
python skills/wfx/wfx.py orch next <slug>
```

prints the phase, the worker, a one-line summary, the **paste-ready text** for that worker, the commands and the artifacts. For the agent-workflow stages it passes through `wf next` (role, text, commands) and adds what `wf` cannot see: the optimized request at the start, and the change flow (a newer brief/prompt than the plan chain) which `wf next` reports as `done` until a plan revision exists.

## Human gates (never delegated)

| Gate | Command | Who |
| --- | --- | --- |
| Approve a plan revision | `wf approve WORKFLOW_HANDOFFS/<slug>/plan.r<N>.json` | the human, in their own terminal |
| Accept, iterate, escalate or stop after the review | `wfx orch decide <slug> <outcome> --reason "…"` | the human |
| Accept the reservations of a change certificate | `wfx orch accept-reservations <slug> --reason "…"` | the human |
| Approve a Memory Bank proposal | `wfx mb approve <proposal> --statement "…"` | the human |
| Close the loop | `wfx orch close <slug> --outcome accepted\|stopped\|escalated --reason "…"` | the human |

## Prompt optimizer (summary)

The optimizer's job is to hand the Promptizer a request that needs no clarification: one objective, scope, constraints (the request's and the Memory Bank's), checkable acceptance hints, non-goals, honest assumptions, at most one blocking question — plus the real digests of what to index. The deterministic quality gate (objective, scope paths, frozen paths, acceptance, questions, secrets, Memory Bank context, length, placeholders, change baseline) is in `wfx orch optimize`; the judgement is the agent's. Full procedure: `references/prompt-optimizer.md`.

## Rules

- Autonomy level 0: nothing is launched automatically. `wfx orch next` prints; humans and handoff buttons launch.
- State is derived; the ledger holds only human decisions and loop boundaries. Never edit an event or an artifact to change the state.
- A loop belongs to one task slug (the agent-workflow change path keeps the slug). Several tasks = several loops.
- Bounded: default 3 iterations (`WFX_MAX_ITERATIONS`), escalation on no progress.
- Everything the orchestrator writes is create-only and validated.

## Reference

- `references/prompt-optimizer.md` — the integrated prompt optimizer.
- `references/loop-state.md` — phases, derivation, events, recoveries.
- `templates/request.template.json` — the `optimized` object for `--packet`.
- `skills/wfx/SKILL.md` — the commands.

## Done when

Every phase of the loop was derived from artifacts, every gate was passed by a human, the loop is closed with a recorded outcome, and the Memory Bank holds what the loop taught.
