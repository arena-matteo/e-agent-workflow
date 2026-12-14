# Rubric — what the Evaluator assesses

Read the Markdown twin of the dossier first, then the delivered files. A review is a short, checkable argument, not an essay.

## Dimensions

| Dimension | Ask | Typical evidence |
| --- | --- | --- |
| Correctness | Does the delivered code do what each criterion says, including edge cases the criterion implies? | The code you read at `path:lines`; the stored check result (`evidence_summary.exit_code`) |
| Criteria coverage | Is every criterion backed by a check that would fail if the behaviour broke? Is the stored command the approved one? | Trace matrix; signal `evidence-command-mismatch` |
| Regression risk | Could the change break behaviour outside its scope (callers, shared state, formats)? Is a regression check in place? | Callers found with search; the Memory Bank `verification` commands |
| Tests | Are behaviours, edges and failure paths covered; are the tests independent and deterministic? | The test files you read; `tests-not-touched` signal |
| Scope and preservation | Only paths in the approved scope changed? No frozen path touched? Constraints respected? | Signals `scope-violation`, `frozen-touched`; Memory Bank constraints in the dossier |
| Security and data | Input validation, secrets, injection, unsafe defaults, personal data | The code; project constraints |
| Maintainability | Readable, consistent with the conventions of the Memory Bank, no dead code or duplication introduced | Conventions entries; neighbouring code |
| Documentation | Public behaviour documented where the project documents it | Docs the project already has |
| Evidence integrity | Chain validated, evidence current, reports consistent with the files | `integrity`, signals `integrity-*`, `evidence-*` |
| Decision consistency | Does the change contradict an accepted decision (ADR) of the Memory Bank? | Decisions listed in the pack |

A lens (`security`, `tests`, `architecture`, …) narrows the review to the matching dimensions; say so in `summary`.

## Severity

| Severity | Meaning | Effect |
| --- | --- | --- |
| `blocker` | A criterion is broken, data or security is at risk, a frozen path or the scope was violated, or the evidence cannot be trusted | Verdict cannot be better than `CHANGES_REQUESTED` |
| `major` | A defect or gap that should be fixed before the work is accepted (wrong edge-case behaviour, missing test for a stated criterion, regression risk with no check) | Same |
| `minor` | Worth fixing, does not block acceptance (naming, small duplication, missing docstring) | The verdict may stay `APPROVE` when the point is truly cosmetic, or be `APPROVE_WITH_RESERVATIONS` when you want the human to acknowledge it |
| `info` | Observation, praise, or an idea outside this delivery | No effect |

Be conservative with `blocker`: it stops a delivery. Do not inflate severity to get attention.

## Evidence standard

- Every blocker and major finding states what you **observed** and how: `Read src/exporter.py lines 1-2: values are joined without quoting`, or `evidence/step-1.AC1.r1.json: exit_code 1`.
- Give `location.path` (a project file), `lines` and the file `sha256` from the dossier so the finding is anchored to the version you read; or name the criteria it breaks (`criterion_refs`).
- Add a `verification_hint` (instruction + expected result, `match.exit_code` when mechanical) when a check would prove the fix. The Optimizer turns it into a `CRn` criterion.
- A criterion you could not verify is `UNVERIFIABLE`, never `MET`. Put what you could not look at in `limits`.
- Never cite what you did not read. Never turn a hypothesis into a finding: label it in `description` as unconfirmed and keep it `minor` or `info`.

## Test assessment

`test_assessment.adequacy`: `adequate` (every criterion and edge you can name is checked), `gaps` (some behaviour has no check), `missing` (no useful tests), `not_assessed` (you could not read them). One `gaps[]` item per missing check: `target` (the file the check protects), `description`, and a `suggested_check` (the command that would run it and its expected result). Gaps become **test seeds** (plan role `pin`) in the change path: characterization checks that pass on the unchanged code and pin behaviour before a change.

## Signals

Each signal of the dossier is either a finding or dismissed with a reason (in `summary` or `limits`). `blocker` signals (`scope-violation`, `frozen-touched`, `evidence-stale`, `evidence-missing`, `integrity-failed`, `change-not-certified`, `criterion-fail`, `criterion-blocked`) forbid `APPROVE` and `APPROVE_WITH_RESERVATIONS`.

## Anti-patterns

- Rewriting the code in the review: describe the defect and the check; the Executor writes the fix.
- Reviewing files the delivery did not touch (unless a finding needs them as evidence).
- Findings without a way to verify them.
- Repeating a previous finding with different words instead of `prior_ref` / `previous_findings`.
- Approving because the checks passed: criteria passing is necessary, not sufficient.
