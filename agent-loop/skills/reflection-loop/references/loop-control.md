# Loop control — iteration, gate and escalation

## The gate

`wfx reflect gate <slug> [--max-iterations N]` reads the latest dossier, rebuilds the digest of the **current** delivery, takes every review of that dossier (all lenses), validates them and recommends:

| Recommendation | When | Next owner |
| --- | --- | --- |
| `RE-REVIEW` | no dossier; the delivery changed after the dossier (`stale`); no review of the dossier; a review does not validate | Evaluator |
| `ACCEPT` | worst verdict `APPROVE` | Human (accept) |
| `ACCEPT_WITH_RESERVATIONS` | worst verdict `APPROVE_WITH_RESERVATIONS` | Human, with `--accept-reservations` |
| `ITERATE` | worst verdict `CHANGES_REQUESTED`, `iteration < max`, progress is being made | Human decides `iterate`, then the Optimizer |
| `ESCALATE` | worst verdict `BLOCKED`; or `iteration >= max`; or **no progress** | Human |

*Progress*: in iteration 1 there is nothing to compare. From iteration 2, the gate compares the open blocker/major findings with those of the previous iteration (same fingerprint — category, location path and normalized title — or linked with `prior_ref`). If findings of the previous iteration exist and **none** was resolved, the loop is stalled and the gate escalates, whatever the iteration number. New findings next to resolved ones are progress.

The exit code of `wfx reflect gate` is 0 only for `ACCEPT*`.

## The human decision

`wfx orch decide <slug> accept|iterate|escalate|stop --reason "…"` records the outcome as an event. The tool refuses an outcome the gate does not support unless `--override` is given (and records the override). Accepting with reservations needs `--accept-reservations`: the reservations are read and accepted explicitly, never implicitly.

## Escalation: what the human chooses

| Situation | Human options |
| --- | --- |
| Iteration limit reached with open blocker/major findings | Raise the limit by deciding `iterate` with `--override` (recorded), narrow the scope, or stop. Use `skills/feedback-loop/SKILL.md` outcomes R3–R6 for the work that stays open |
| No progress | Diagnose first (R4 semantics): the findings may be wrong, the criteria wrong, or the change too large; split the change, or change the criteria through the change path |
| Blocked evaluation | Supply what is missing (access, evidence), then a new dossier |
| A change certificate is `NOT_CERTIFIED` / `CERTIFIED_WITH_RESERVATIONS` | Follow change-assurance K4–K6; `wfx orch accept-reservations` records an explicit acceptance of the reservations of a certificate |

The loop never retries on its own around an escalation.

## Entering the change path

After `iterate`: `wfx reflect seed <slug>` → `change-seed.r<N>.*`; `wfx orch iterate <slug>` starts the next iteration; the Orchestrator optimizes the request from the seed (`wfx orch optimize <slug> --from-seed <seed>`), producing the text the Promptizer needs. From there it is the unmodified agent-workflow change path: change brief (`payload.change`, `CHANGE kind=…` line) → prompt (`CRn`, `REGn`, DONE WHEN with the certificate verdict) → new plan revision + change record → **human approves the plan revision** → baseline → change → post → certify.

Note: until the Planner writes the new plan revision, `wf status` and `wf next` still describe the previous delivery as `done`. `wfx orch status`/`next` see the change flow (newer brief or prompt than the plan chain) and name the role that acts.

## Limits worth knowing

- The default limit is 3 iterations. A project that wants another value sets the environment variable `WFX_MAX_ITERATIONS` (read by every `wfx` command, including the ones of the orchestrator) or passes `--max-iterations` to `wfx reflect gate`.
- A seed carries one change kind; mixed findings need more than one iteration, by design (change-assurance K11).
- The gate trusts reviews only after validation, but a validated review is still an opinion: `wfx` checks consistency, anchors and evidence references, not the truth of the reviewer's claims. Spot-check blocker findings and approvals, as agent-workflow asks for run files and approvals.
