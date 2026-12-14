# Loop state — phases, derivation, events, recoveries

## Derivation (what `wfx orch status` computes, in this order)

1. No `loop-opened` event → `not-started`. A `loop-closed` event → `closed`.
2. The **iteration** is 1 + the number of `iteration-started` events; the iteration starts at the time of the last `iteration-started` (or `loop-opened`).
3. A Memory Bank exists (`memory-bank/`, or `--kb-dir`) and no pack was written since the iteration started → `context`.
4. No `request.r<N>.json` with this `iteration` → `optimize`.
5. The agent-workflow chain: stage from the artifacts and `wf status --json`:

| Stage | Detected from | Role |
| --- | --- | --- |
| `brief-needed` | no stage artifact | Promptizer |
| `prompt-needed`, `plan-needed` | a brief (resp. prompt) and nothing later | Prompter (resp. Planner) |
| `change-prompt-needed` / `change-plan-needed` | a brief (resp. prompt) **newer than the one the latest plan was derived from** (predecessor chain) | Prompter / Planner |
| `change-brief-needed` | iteration ≥ 2 and no plan newer than `baseline_plan_revision` yet | Promptizer |
| `plan-review` | `wf` phase `plan-draft` | HUMAN (`wf approve`) |
| `execute` | `wf` phase `approved` / `executing` | Executor |
| `certify`, `certificate-failed`, `reservations` | `wf status` → `change.records[-1]` (no certificate / `NOT_CERTIFIED` / `CERTIFIED_WITH_RESERVATIONS` without a `reservations-accepted` event) | Executor / HUMAN |
| `delivered` | `wf` phase `done` and the change certificate is fine, and (iteration ≥ 2) a plan newer than the baseline is approved | — (evaluation) |

   Why not just `wf next`: for a change to delivered work, `wf next` and `wf status.phase` keep saying `done` until the Planner writes the new plan revision. The orchestrator compares revisions along the predecessor chain to see the change flow earlier.
6. Delivered → no dossier of the current delivery (digest) → `evaluate / dossier`; no review of it → `evaluate / review`; `wfx reflect gate` says `RE-REVIEW` → `evaluate / review`.
7. A review exists and the gate has a recommendation: no `decision` event for this iteration → `decide`.
8. Decision `iterate`: no fresh seed → `improve`; seed ready → `next-iteration`. Decision `accept`: learnings present and no resolved Memory Bank update → `memory-update` (`propose`, then `approve`, then `apply`); otherwise `close`. Decision `escalate`/`stop` → `close`.

`wf` missing: stages are derived from the files (`workflow_stage` falls back to the report files) and the delivered state is labelled as such; evaluation then reports unvalidated integrity.

## Events (`orchestration/events/<seq>-<type>.json`, contract `loop-event`)

| Type | `data` | Written by |
| --- | --- | --- |
| `loop-opened` | `request {text, sha256}` | `orch init` |
| `decision` | `outcome` (`accept`/`iterate`/`escalate`/`stop`), `reason`, `iteration`, `gate`, `reviews`, `override?` | `orch decide` (human) |
| `reservations-accepted` | `scope` (`review` / `change-certificate`), `reason` | `orch decide … --accept-reservations`, `orch accept-reservations` (human) |
| `iteration-started` | `iteration`, `seed {path, sha256}`, `baseline_plan_revision` | `orch iterate` |
| `kb-update` | `outcome` (`applied`/`rejected`/`deferred`), `reason` | `orch kb-update`, `orch close --skip-memory` |
| `loop-closed` | `outcome` (`accepted`/`stopped`/`escalated`), `reason` | `orch close` (human) |
| `note` | free | `append_event` (programmatic) |

Events are numbered with the next free sequence; a taken number is skipped, so two people writing at the same time do not overwrite each other.

## Rules the tools enforce

- `decide` only in phase `decide`; `accept`/`iterate` only when the gate supports them (or `--override`, recorded); reservations need `--accept-reservations`; a reason of at least 3 characters.
- `iterate` (start of the next iteration) only in phase `next-iteration`.
- `close … --outcome accepted` only from phase `close` (or `memory-update` with `--skip-memory`, recorded as a deferred Memory Bank update).
- A closed loop accepts nothing more.

## Recoveries

| Symptom | Cause | Action |
| --- | --- | --- |
| `wfx orch next` says `context` again | a new iteration, or the pack predates this iteration | `wfx mb pack <slug> --query …` |
| Warning: the Memory Bank changed after the pack was frozen | live entries changed while the task is in the workflow, evaluation or decision phase (not shown after the decision: the pack is no longer consumed, and an accepted proposal changes the Memory Bank on purpose) | Human decides whether the task needs a new pack revision |
| `evaluate / dossier` after a review existed | the delivery changed (a file or a report) | Build a new dossier and review again |
| Gate `RE-REVIEW` with a validation error | the review is inconsistent | Evaluator writes the next revision |
| `optimize` fails quality checks | see `prompt-optimizer.md` | Fix the input |
| `wf validate` says `Stale artifact` for an indexed pack/request/seed | the file changed after it was indexed | Restore it, or ask for the next revision and a new brief/prompt/plan revision that indexes it |
| `change-brief-needed` forever | the Promptizer has not written `brief.r<N>.json` | Give the Promptizer the printed prompt |
| Two people decided differently | two `decision` events for one iteration | The last one wins in `status`; settle it between you and record a `note` |
