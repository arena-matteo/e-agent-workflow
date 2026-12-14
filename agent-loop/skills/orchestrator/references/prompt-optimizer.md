# Prompt optimizer — the integrated promptizer of the orchestrator

The agent-workflow **Promptizer** classifies a request, gathers the minimum context and writes the brief; it asks at most one question. A vague request makes it ask, guess or over-read. The optimizer removes what can be known **before** it starts, and hands it a request it can classify immediately, with the Memory Bank context already frozen and the digests it cannot compute.

It is a **pre-stage**, not a replacement: it writes no brief, no implementation prompt, no plan. It adds nothing the user did not ask for.

## Inputs

| Input | From |
| --- | --- |
| Raw request (`wfx orch init` refuses text that looks like a secret) | the `loop-opened` event |
| Memory Bank pack of this iteration | `WORKFLOW_HANDOFFS/<slug>/context/kb-pack.r<N>.json`: constraints, frozen paths, verification commands, `KB-PACK` artifact |
| The project | to verify that the paths exist and which checks exist |
| Change seed (iteration ≥ 2) | `reflection/change-seed.r<N>.json` |

## Procedure

| Step | Do | Do not |
| --- | --- | --- |
| P1 Understand | Keep the user's outcome and words; identify what is asked and what is context | Add scope or "improvements" |
| P2 Objective | One sentence: verb + object + where (`Add a to_csv function to src/exporter.py with a unit test`). 8–400 characters, one line | Several outcomes in one request; multi-operation work is classified `substantial` by the Promptizer, not split by you |
| P3 Class hint | `question` (no file change needed), `small_change`, `substantial`, or `unspecified` | Treat the hint as binding: the Promptizer confirms or corrects it |
| P4 Scope | `allowed_paths`: workspace-relative files or directory prefixes you verified (or a path that will be created, said so in `assumptions`); `exclusions` and `constraints` from the request. The tool appends the Memory Bank constraints (`SAFE-n`) and frozen-path exclusions | Use globs or absolute paths; allow a path inside a frozen path |
| P5 Acceptance | Each hint is `COMMAND => EXPECTED RESULT` (`--accept`) or `CONDITION => OBSERVABLE RESULT` (`--accept-observation`). Reuse the Memory Bank verification commands where they fit | Invent a test command or a result you have not seen the project provide |
| P6 Honesty | `non_goals` stated; every inference as an `assumption` (rendered `[ASSUMPTION] …`); at most **one** `blocking_questions` item, only when the answer changes the outcome | Ask optional questions; hide a guess as a fact |
| P7 Optimize | Run `wfx orch optimize <slug> …` (flags) or `--packet <file>` (an `optimized` object, `templates/request.template.json`). Read every quality check; fix the input | Use `--force` to publish a failing packet |
| P8 Hand over | Give the printed paste-ready prompt to the Promptizer (offer the handoff). It reads `request.r<N>.md` and indexes `REQ` and `KB-PACK` with the printed digests | Edit the files the tool wrote: a new request is the next revision |

## The packet (`request.r<N>.json`, contract `request-packet`)

| Field | Content |
| --- | --- |
| `raw_request` | the original text and its SHA-256 |
| `optimized.objective` | P2 |
| `optimized.task_class_hint` | `question`, `small_change`, `substantial`, `unspecified` |
| `optimized.change` | `null`, or `{kind, trigger, baseline_plan {path, revision}, seed {path, sha256}}` for a change (iteration ≥ 2) |
| `optimized.scope` | `allowed_paths`, `exclusions`, `constraints` (request + Memory Bank) |
| `optimized.acceptance_hints[]` | `{id, condition, verification {kind, instruction, expected_result, match?}}` (ids `H1`…, or `CRn`/`REGn` from a seed) |
| `optimized.non_goals`, `assumptions`, `blocking_questions` | P6 |
| `envelope.artifacts` | `REQ` (the Markdown twin with its digest), then the artifacts of the seed (`SD-SEED`, `SD-PLAN`, …; the pack the delivered iteration used becomes `SD-KB-PACK`, history only) and the `KB-PACK` of **this** iteration — the items the Promptizer indexes as they are |
| `envelope.facts` | the seed's facts (`SD-F1`…) for a change; none for a new task |
| `quality` | `{passed, checks[]}` |
| `promptizer_prompt` | the paste-ready text |

## Quality checks (deterministic, `wfx orch optimize`)

| Check | Passes when | Fix |
| --- | --- | --- |
| `objective` | one line, 8–400 characters | Rewrite it as one outcome |
| `scope-paths` | every allowed path is workspace-relative (no `..`, drive or illegal characters) | Fix the path |
| `frozen-paths` | no allowed path is inside a frozen path (a parent directory of one passes, with a note: keep step paths away from the frozen file) | Narrow the path or ask a human to unfreeze it |
| `acceptance` | at least one acceptance hint | Add `--accept` / `--accept-observation`, or ask the one blocking question |
| `questions` | at most one blocking question | Keep the one that matters |
| `no-secrets` | no secret-looking text in the request, packet or prompt | Mask it and open a new loop |
| `kb-context` | a pack of this iteration exists, or the project has no Memory Bank | `wfx mb pack <slug> --query …` |
| `length` | the Promptizer prompt is at most 6 000 characters | Shorten constraints and hints |
| `placeholders` | no `<FILL` left | Fill it |
| `change-baseline` | (change) the baseline plan file exists | Check the seed |

## Examples

Raw request:

> can you add csv export to the exporter, ideally with a test, don't touch core

Optimized:

```
wfx orch optimize report-export \
  --objective "Add a to_csv function to src/exporter.py with a unit test" \
  --task-class small_change --allow src --allow tests \
  --exclude "src/core.py stays unchanged" \
  --accept "python -m unittest discover -s tests => exit code 0" \
  --assumption "src/exporter.py does not exist yet and is created by this task"
```

The tool adds the Memory Bank constraints, the frozen-path exclusions and the `KB-PACK` artifact, and prints the prompt for the Promptizer.

Iteration 2 (from the seed of the Optimizer):

```
wfx orch optimize report-export --from-seed WORKFLOW_HANDOFFS/report-export/reflection/change-seed.r1.json
```

The objective defaults from the observed defect, the allowed paths from the seed's affected paths (+ the task folder, which the change path requires), the acceptance hints from the seed's `CRn`/`REGn` candidates, and the prompt starts with the seed's change instruction (`CHANGE kind=…`, the new brief revision, what to index).

## Anti-patterns

- Rewriting the user's request into something grander. The optimizer shrinks ambiguity, it does not enlarge scope.
- A request with no way to tell it is done: acceptance hints are the point.
- Constraints copied from memory instead of the pack: the tool adds the real ones.
- Publishing a failing packet with `--force` and hoping the Promptizer copes.
