# Context pack reference

The pack is the **only** way the Memory Bank reaches agent-workflow. It is built to be read by roles that have no terminal and cannot compute a hash.

## Files

`wfx mb pack <slug> [--query Q] [--tag T] [--path P] [--include ID] [--extra-kb [alias=]PATH] [--lean] [--budget N] [--max-facts N]` writes two create-only files (next free revision `N`, never overwritten):

| File | For | Content |
| --- | --- | --- |
| `WORKFLOW_HANDOFFS/<slug>/context/kb-pack.r<N>.md` | Reading (human and agent) | A header, a table of the sources and why each was chosen, then every selected entry verbatim (its own H1 dropped, headings demoted one level), then the omitted entries |
| `WORKFLOW_HANDOFFS/<slug>/context/kb-pack.r<N>.json` | Copying | The `kb-pack` contract (`skills/wfx/contracts/kb-pack.schema.json`): selection, sources with digests, omitted entries, warnings and `envelope` |

## `envelope`: the fragments to paste

| Field | Paste into | Notes |
| --- | --- | --- |
| `artifacts[]` | `artifacts` | One item: `{id: "KB-PACK", path, purpose, sha256}`; the digest is of the exact bytes of the `.md` file, which is what `wf validate --check-files` recomputes |
| `facts[]` | `context.facts` | `{id: "KB-ARCH-2", statement, source_ref: "KB-PACK", locator: "line 46 (Architecture > Modules)"}`; copy **only the facts you rely on** |
| `constraints[]` | `scope.constraints` | One string per `SAFE-n` fact, prefixed with its id |
| `exclusions[]` | `scope.exclusions` | One string per frozen path |
| `frozen_paths[]` | Planner: keep step `paths` outside | Not an envelope field |
| `verification[]` | acceptance criteria | `{id, description, command, expected_result, match?}`: the shape of `acceptance_criteria[].verification` (`kind: "command"`, `instruction` = `command`) |

The locator is a line number **of the pack file**, so a reader can open `kb-pack.r<N>.md` at that line and find the fact id in brackets.

## Rules

1. **Frozen.** A pack is never edited and never replaced. A newer pack is a new revision; envelopes already written keep pointing at the revision they indexed.
2. **Drift.** `wfx mb drift <slug>` compares the sources of the latest pack with the live entries (`changed`, `missing`) and re-runs the selection (`added`). Exit code 1 means stale. Stale is information for the human, not an error of the task: the human decides whether the running task needs a new pack.
3. **Budget.** The default budget is 12 000 characters (about 3 000 tokens). `safety`, `verification` and `--include`d entries are never dropped; others are dropped by score when the budget is exceeded and listed as `budget` in `omitted`. Roles read an omitted entry only when the task needs it, and ask for a new pack instead.
4. **Selection.** Mandatory: `safety`, `verification`. Baseline (unless `--lean`): `core`, `volatile`. Candidates (`topic`, accepted `decision`): score = 3 per matching `--tag`, 2 per `--path` overlap, 1 per query keyword found in title/tags/summary, 0.5 per keyword found in the body (at most 3); a candidate needs a score of at least 1. Unfilled templates and non-accepted decisions are listed in `omitted` (`unfilled`, `proposed`, `superseded`, `rejected`).
5. **Other Memory Banks.** `--extra-kb portfolio=../portfolio-kb` reads another Memory Bank read-only (for decisions that span projects). Its entries are namespaced (`portfolio.adr-0100`, fact ids `KB-portfolio-ADR100-1`), and the pack copies what it needs: the envelope only ever points at the pack inside the workspace. The path is stored in the pack JSON (use a relative path so teammates can reproduce `drift`).
6. **Newlines.** Packs are written with LF. Add `WORKFLOW_HANDOFFS/** text eol=lf` to `.gitattributes` (agent-workflow's own repository does) or an `autocrlf` checkout changes the bytes and `wf validate` reports `Stale artifact`.
7. **Secrets.** A Memory Bank with secret-looking content cannot be packed (`wfx mb lint` errors).

## How `wf` sees a pack

- `wf status` and `wf next` read only the stage files of a task folder (`brief.r<N>.json`, `prompt.r<N>.json`, `plan.r<N>[.approved].json`, `report.<step>.r<N>.json`) and `change/`: the `context/` folder is ignored, except through the artifacts an envelope indexes.
- An indexed pack is validated like any artifact: it must exist and its SHA-256 must match. Deleting or editing it makes `wf validate --check-files` fail with `Missing artifact` / `Stale artifact` — by design.
- The approved plan digest covers `artifacts`, so the pack revision a plan used is part of what the human approved.

## Example (abridged)

```json
{
  "kind": "kb-pack", "version": "1.0", "task_id": "report-export", "revision": 1,
  "sources": [{"id": "safety", "path": "memory-bank/safety.md", "kind": "safety", "origin": "project", "sha256": "…", "reason": "safety", "score": 0.0}],
  "pack": {"path": "WORKFLOW_HANDOFFS/report-export/context/kb-pack.r1.md", "sha256": "…"},
  "envelope": {
    "artifacts": [{"id": "KB-PACK", "path": "WORKFLOW_HANDOFFS/report-export/context/kb-pack.r1.md", "purpose": "Frozen Memory Bank context for this task (pack r1)", "sha256": "…"}],
    "facts": [{"id": "KB-SAFE-1", "statement": "Standard library only.", "source_ref": "KB-PACK", "locator": "line 25 (Safety and preservation > Constraints)"}],
    "constraints": ["SAFE-1: Standard library only."],
    "exclusions": ["Do not modify the frozen path src/core.py (Memory Bank safety entry)"],
    "frozen_paths": ["src/core.py"],
    "verification": [{"id": "VER-1", "description": "Unit tests", "command": "python -m unittest discover -s tests", "expected_result": "exit code 0", "match": {"exit_code": 0}}]
  }
}
```
