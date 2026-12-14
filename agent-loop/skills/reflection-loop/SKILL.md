---
name: reflection-loop
description: Evaluator–Optimizer loop for software delivered by agent-workflow. Use to review a delivered task against its approved criteria (code review and test assessment), decide whether to iterate, turn findings into a change for the agent-workflow change path, and turn learnings into Memory Bank proposals.
---

# Reflection Loop (Evaluator–Optimizer)

Two separate roles improve what agent-workflow delivered, without ever bypassing its gates:

- the **Evaluator** (critic) reads a **dossier** of the delivery and writes a **review**: a verdict, one assessment per acceptance criterion, findings with evidence, a test assessment and learnings;
- the **Optimizer** (generator of improvements) turns the open findings into a **change seed** — the input of the agent-workflow change path — and the learnings into a Memory Bank proposal.

Neither role edits the project. Code and tests are written only by the agent-workflow Executor under a plan a human approved: that is how a fix or a missing test (`plan role pin`) gets made. The loop is bounded: a **gate** recommends accept, iterate or escalate, and a **human** decides.

```
delivered task ──dossier──► Evaluator ──review──► gate ──(human decides)──► iterate: Optimizer ──seed──► agent-workflow change path ─┐
      ▲                                              │                                                                              │
      └──────────────────────────────────────────────┴── accept / escalate / stop ◄──────────────────────── next delivery ◄───────────┘
```

## What the Evaluator reads (how "delivered software" is made readable)

`wfx reflect dossier <slug>` assembles, from the real task folder and through the public `wf` command line only:

| Part | Source | Why |
| --- | --- | --- |
| Criteria trace (criterion → steps → results → evidence file → exit code) | latest **approved** plan, `report.<step>.r<N>.json`, `evidence/*.json` | The execution record the review rests on |
| Delivered files (`path`, lines, bytes, SHA-256, steps, in scope) | `changed_paths` of the PASS reports | What to read, and a fingerprint of what was reviewed |
| Integrity of the chain | `wf validate --check-files` on the approved plan, its prompt and brief, and every report | An invalid chain cannot be approved |
| Change assurance | `wf status --json` → change records and certificate verdicts | Reservations and failed certificates |
| Memory Bank constraints | the latest `kb-pack.r<N>.json` of the task | Frozen paths, constraints, verification commands, drift |
| Earlier reviews | `reflection/review*.json` | Iteration history |
| **Signals** | computed | Deterministic observations: `scope-violation`, `frozen-touched`, `evidence-stale`, `evidence-missing`, `evidence-command-mismatch`, `criterion-fail/blocked/not-run`, `integrity-failed`, `integrity-unchecked`, `change-not-certified`, `change-reservations`, `change-uncertified`, `delivered-missing`, `high-retries`, `tests-not-touched`, `kb-drift` |

The dossier's `source_digest` fingerprints the delivery (plan, reports, delivered files, certificates). A review names that digest: if the delivery changes, the review is stale and the gate says so.

## Procedure

| Step | Owner | Command / artifact | Gate |
| --- | --- | --- | --- |
| E1 Dossier | Evaluator (or human) | `wfx reflect dossier <slug>` → `reflection/dossier.r<N>.json` + `.md` | — |
| E2 Review | Evaluator | `reflection/review.r<N>.json` (or `review.<lens>.r<N>.json`), then `wfx validate <review>` | — |
| E3 Gate | anyone | `wfx reflect gate <slug>` → `ACCEPT`, `ACCEPT_WITH_RESERVATIONS`, `ITERATE`, `ESCALATE`, `RE-REVIEW` | recommendation only |
| E4 Decision | **Human** | `wfx orch decide <slug> accept\|iterate\|escalate\|stop --reason "…"` | the human decides |
| O1 Seed | Optimizer | `wfx reflect seed <slug>` → `reflection/change-seed.r<N>.json` + `.md` | after `iterate` |
| O2 Change | agent-workflow | Promptizer → Prompter → Planner → (human approves the plan revision) → Executor, then certificate | all the usual gates |
| O3 Learn | Optimizer + Memory Keeper | `wfx reflect learn <slug>`; a human approves; `wfx mb apply` | human approval |

After O2 the delivery has changed: build a new dossier (iteration + 1) and review it again. The review's `previous_findings` account for every open blocker/major finding of the previous iteration.

## Lenses (parallel reviewers)

A review has a `lens` (default `general`). Several Evaluators can review the same dossier at the same time with different lenses (`security`, `tests`, `architecture`, …), each writing `review.<lens>.r<N>.json`. The gate takes the **worst** verdict across the lenses of the current dossier and merges their open findings. Use lenses to split work between people, not to hide findings.

## From findings to the change path

The seed carries what the agent-workflow change path (`skills/change-assurance/SKILL.md`, C0–C6) asks for and nothing else:

| Seed field | Used for |
| --- | --- |
| `change {kind, trigger, observed, expected}` | The Promptizer's `payload.change` and the `CHANGE kind=… task=… baseline_plan=… rev=…` line |
| `baseline_plan {path, revision, sha256}` | `payload.change.baseline_plan` |
| `envelope.artifacts` (`SD-PLAN`, `SD-RPT-<step>`, `SD-REVIEW`, `SD-DOSSIER`, `KB-PACK`) with real digests | `artifacts` of the change brief |
| `envelope.facts` (`SD-F1`, …) | `context.facts` (`source_ref` = the review artifact) |
| `candidate_criteria.change` (`CR1`…) and `.regression` (`REG1`…, from the Memory Bank verification commands and the original criteria) | the Prompter's `CRn` / `REGn` criteria |
| `test_seeds` (plan role `pin`) | characterization checks the Planner adds before the baseline step |
| `affected_paths`, `regression_hint` | the change record's impact and regression sections; paths outside the approved scope are flagged (K8) |
| `deferred` | findings kept out of this change (change-assurance K11: backlog, one change at a time) |
| `promptizer_handoff` | the exact text to give the Promptizer |

One seed = one change kind (`fix`, `change_request` or `evolution`); the others stay `deferred`.

## Stop rules (see `references/loop-control.md`)

- `ACCEPT` needs every criterion `MET`, no open blocker/major finding, validated artifacts and no blocker signal.
- `ITERATE` while iterations remain (default 3) and the loop makes progress: in iteration 1 there is nothing to compare; later, at least one blocker/major finding of the previous iteration must have been resolved.
- `ESCALATE` at the iteration limit, when **no** earlier blocker/major finding was resolved (no progress), or when a review is `BLOCKED`: a human chooses among the feedback-loop outcomes R3–R6 or the change-assurance cases K4–K6.
- `RE-REVIEW` when there is no dossier or review for the current delivery, or a review does not validate.

## Reference

- `references/rubric.md` — what to assess, severities, evidence standard, test adequacy.
- `references/review-contract.md` — every field and rule of the review.
- `references/loop-control.md` — iteration, gate table, escalation mapping.
- `templates/review.template.json` — the review skeleton.
- `skills/wfx/SKILL.md` — the commands.

## Done when

Every review of the current dossier validates; the gate recommendation is recorded as a human decision; every iterate decision produced a seed that entered the change path; the learnings are in an approved proposal or consciously dropped.
