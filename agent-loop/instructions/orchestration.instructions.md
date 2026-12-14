---
description: >-
  Rules for the files below WORKFLOW_HANDOFFS/<slug>/orchestration/: the create-only event ledger and the revisioned optimized
  request packets. Load when reading or writing anything in an orchestration folder.
applyTo: "WORKFLOW_HANDOFFS/**/orchestration/**"
---

# How to Work With an Orchestration Folder

## When to invoke this instruction

Load it whenever you read or create a file in `WORKFLOW_HANDOFFS/<slug>/orchestration/`.

## Files

| File | Written by | Meaning |
| --- | --- | --- |
| `events/<seq>-<type>.json` | `wfx orch …` | One create-only event of the loop: `loop-opened`, `decision`, `iteration-started`, `reservations-accepted`, `kb-update`, `loop-closed`, `note`. Only human decisions and loop boundaries are stored; everything else is derived from the artifacts |
| `request.r<N>.md` + `.json` | `wfx orch optimize` | The optimized request. The Markdown is what the Promptizer reads and indexes as artifact `REQ`; the JSON is the contract, with ready-to-paste `envelope.artifacts` |

## Rules

- Create-only: never edit or delete an event or a request. A new request is the next revision; a decision cannot be undone, only followed by another event.
- Never write an event by hand: use `wfx orch …` (it numbers, validates and avoids collisions). Never name a file here `brief.*`, `prompt.*`, `plan.*` or `report.*`.
- A request is bound to its iteration. The Promptizer indexes `request.r<N>.md` with the digest printed by the tool.
- Human decisions (`decide`, `close`, `accept-reservations`) are recorded only on the human's explicit instruction.
- No secrets or personal data in a request; mask them before `orch init`.
