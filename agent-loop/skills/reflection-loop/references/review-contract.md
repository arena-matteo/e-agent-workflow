# Review contract

`review.r<N>.json` (or `review.<lens>.r<N>.json`) is the `review` contract of `skills/wfx/contracts/review.schema.json`, plus the semantic rules below that `wfx validate` and `wfx reflect gate` enforce. Start from `templates/review.template.json`; any string that still starts with `<FILL` is rejected.

## Fields

| Field | Rule |
| --- | --- |
| `kind`, `version` | `review`, `1.0` |
| `review_id` | `<slug>.review.r<N>` (add `.<lens>` for a lens) |
| `task_id`, `revision`, `iteration`, `lens`, `mode` | the task slug; the file's `r<N>`; the loop iteration (see below); `general` or `[a-z][a-z0-9-]*`; `delivery` |
| `created_at`, `reviewer` | RFC 3339 UTC time (`2026-12-11T15:00:00Z`) — ask the user if you cannot know it; the agent or person |
| `dossier` | `{path, sha256, source_digest}` copied from the dossier you reviewed (`sha256` = of the dossier JSON file, `source_digest` = the field in it) |
| `verdict` | `APPROVE`, `APPROVE_WITH_RESERVATIONS`, `CHANGES_REQUESTED`, `BLOCKED` |
| `summary` | A few sentences: the verdict's reason, which signals you confirmed or dismissed |
| `criteria_assessment[]` | Exactly one `{criterion_ref, status, basis, note}` per criterion of the dossier. `status`: `MET`, `PARTIAL`, `NOT_MET`, `UNVERIFIABLE`; `basis`: `evidence`, `code_read`, `both`, `none` |
| `findings[]` | `{id, severity, category, title, description, status, location?, criterion_refs?, evidence?, recommendation?, change_kind?, verification_hint?, prior_ref?}` |
| `previous_findings[]` | `{ref: "F1@r1", status: resolved\|still_open\|wont_fix, note?}` — the fate of earlier findings (`F1` of review revision 1) |
| `test_assessment` | `{adequacy, notes, gaps[]}` (see the rubric) |
| `kb_learnings[]` | `{id, type, statement, source?}`; `type`: `decision`, `lesson`, `convention`, `constraint`, `progress`, `issue`, `context` |
| `limits[]` | What you did not or could not evaluate |

Finding enums: `severity` `blocker|major|minor|info`; `category` `correctness|regression|tests|security|scope|maintainability|docs|evidence|kb_conflict|other`; `status` `open|resolved|wont_fix`; `change_kind` `fix|change_request|evolution` (default `fix` when seeded). `title` 3–160 characters. `location` = `{path, lines?, sha256?}`. `verification_hint` = `{instruction, expected_result, kind?, match?}` with `match` `{exit_code}` or `{regex}`.

## Rules checked by `wfx validate` (errors unless marked)

1. Schema valid; no unknown fields.
2. The dossier exists, its file digest equals `dossier.sha256` (else the dossier changed after the review) and its `source_digest` equals `dossier.source_digest`; same `task_id`.
3. Every dossier criterion is assessed exactly once; no unknown criterion.
4. Finding ids are unique; a blocker or major **open** finding has `evidence` and a `location` or `criterion_refs`; `criterion_refs` exist.
5. Verdict consistency:

| Verdict | Allowed when |
| --- | --- |
| `APPROVE` | no open blocker/major, no `NOT_MET`/`PARTIAL`/`UNVERIFIABLE`, dossier integrity validated (`all_ok`), no `blocker` signal |
| `APPROVE_WITH_RESERVATIONS` | no open blocker/major, no unmet criterion, no `blocker` signal, **and** a reason: an open minor finding, an `UNVERIFIABLE` criterion, a `limits` entry, or integrity not validated |
| `CHANGES_REQUESTED` | an open blocker/major finding, or a `NOT_MET`/`PARTIAL` criterion |
| `BLOCKED` | `limits` explains what could not be evaluated (invalid evidence, no access, …) |

6. `iteration` = 1 + the highest iteration of reviews of **earlier dossiers** (same dossier = same iteration, so lenses agree).
7. Warnings: a `location.sha256` that no longer matches the file, a `location.path` that does not exist, a previous open blocker/major finding not accounted for.
8. No secret-looking text; no `<FILL` placeholder.

## Iterations

Iteration 1 reviews the first delivery. When the human decides `iterate`, the change path runs and the delivery changes; the new dossier (`dossier.r<M>.json`, a different `source_digest`) is iteration 2, and so on. In iteration ≥ 2, account for the open blocker/major findings of the previous iteration: list them in `previous_findings` (`resolved`, `still_open`, `wont_fix`) or keep the finding open with `prior_ref: "F1@r1"`. The gate uses these links (and a title/location fingerprint) to tell progress from repetition.

## Minimal valid example

```json
{
  "kind": "review", "version": "1.0", "review_id": "demo.review.r1", "task_id": "demo", "revision": 1, "iteration": 1,
  "lens": "general", "mode": "delivery", "created_at": "2026-12-11T15:00:00Z", "reviewer": "Evaluator",
  "dossier": {"path": "WORKFLOW_HANDOFFS/demo/reflection/dossier.r1.json", "sha256": "<64 hex>", "source_digest": "<64 hex>"},
  "verdict": "CHANGES_REQUESTED",
  "summary": "AC1 and AC2 pass, but to_csv does not quote values that contain commas.",
  "criteria_assessment": [
    {"criterion_ref": "AC1", "status": "MET", "basis": "both", "note": "check exit 0; code agrees"},
    {"criterion_ref": "AC2", "status": "MET", "basis": "evidence", "note": "unittest exit 0"}
  ],
  "findings": [{
    "id": "F1", "severity": "major", "category": "correctness", "status": "open",
    "title": "to_csv does not quote values that contain commas",
    "description": "A value like 'a,b' yields an ambiguous row.",
    "location": {"path": "src/exporter.py", "lines": "1-2", "sha256": "<64 hex from the dossier>"},
    "criterion_refs": ["AC1"], "evidence": "Read src/exporter.py: values are joined without quoting.",
    "recommendation": "Quote values with commas", "change_kind": "fix",
    "verification_hint": {"instruction": "python -m unittest discover -s tests", "expected_result": "exit code 0", "match": {"exit_code": 0}}
  }],
  "test_assessment": {"adequacy": "gaps", "notes": "Only the happy path is tested.", "gaps": [
    {"id": "T1", "target": "tests/test_exporter.py", "description": "no test with a comma in a value", "suggested_check": {"instruction": "python -m unittest discover -s tests", "expected_result": "exit code 0"}}]},
  "kb_learnings": [{"id": "L1", "type": "lesson", "statement": "CSV exporters must quote values containing the delimiter"}],
  "limits": []
}
```
