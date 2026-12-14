---
description: >-
  Rules for the files below WORKFLOW_HANDOFFS/<slug>/reflection/: dossiers, reviews and change seeds are create-only,
  revisioned and bound to the delivery they describe. Load when reading or writing anything in a reflection folder.
applyTo: "WORKFLOW_HANDOFFS/**/reflection/**"
---

# How to Work With a Reflection Folder

## When to invoke this instruction

Load it whenever you read or create a file in `WORKFLOW_HANDOFFS/<slug>/reflection/`.

## Files

| File | Written by | Meaning |
| --- | --- | --- |
| `dossier.r<N>.json` + `.md` | `wfx reflect dossier` | The delivery as it is now: criteria trace, delivered files with SHA-256, integrity, signals, Memory Bank constraints. `source_digest` identifies the exact state |
| `review.r<N>.json`, `review.<lens>.r<N>.json` | Evaluator | One verdict of one lens on one dossier |
| `change-seed.r<N>.json` + `.md` | `wfx reflect seed` | Open findings turned into the input of the agent-workflow change path |

## Rules

- Create-only: never edit or delete an existing file here. A correction is the next revision (`r<N+1>`).
- A review is bound to a dossier by path, `sha256` and `source_digest`. If the delivery changes afterwards (a file, a report), the dossier is stale: build a new one and review again. `wfx reflect gate` reports it.
- Read-only on the project: reviewing and seeding never change a project file, a plan or a report.
- File names are exact (`review.r1.json`, `review.security.r1.json`): `wfx` finds them by name. Never name a file here `brief.*`, `prompt.*`, `plan.*` or `report.*`.
- Reviews are validated with `python skills/wfx/wfx.py validate <file>`; an unvalidated review is not evidence.
- No secrets or personal data in any text field.
