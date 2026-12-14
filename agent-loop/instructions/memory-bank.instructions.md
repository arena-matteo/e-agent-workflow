---
description: >-
  Rules for the Memory Bank folder: one fact per tagged line, small entries, no secrets, and changes only through approved
  proposals while a workflow task is running. Load when reading or editing anything under memory-bank/.
applyTo: "memory-bank/**"
---

# How to Work With the Memory Bank

## When to invoke this instruction

Load it whenever you read or edit a file below `memory-bank/`, or when a task asks you to use project knowledge.

## Reading

- Workflow roles (Promptizer, Prompter, Planner, Executor, Evaluator) do **not** read the live entries as their source: they read the frozen pack `WORKFLOW_HANDOFFS/<slug>/context/kb-pack.r<N>.md` of their task. The live files can change while a task is in flight; the pack cannot.
- Start from `memory-bank/00-index.md` (generated) only when you curate the Memory Bank itself. Open the entries you need, not all of them.
- Cite knowledge by fact id (`[ARCH-2]`) and, inside an envelope, by `source_ref` + locator as given in the pack JSON.

## Writing (bootstrap or curation session, or `wfx mb apply` of an approved proposal)

- Every entry starts with front matter: `id`, `title`, `kind` (`core`, `safety`, `verification`, `topic`, `volatile`, `decision`), `summary`, `tags`, `updated`; optional `paths`, `status` (decisions only).
- One fact per line: `- [PREFIX-n] statement`, ids unique across the Memory Bank, never reused. Keep facts true, short and checkable.
- Keep entries within their limits (core, safety, verification 150 lines; volatile 200; topic 300; decision 200). Split instead of growing.
- Decisions are never deleted: mark them `superseded` and set `superseded_by`.
- `safety` holds the constraints (`SAFE-n`) and the frozen paths; `verification` holds the checks written as ``- [VER-n] description: `command` -> expected result``. Nothing in the Memory Bank is executed by the tools.
- No credentials, tokens or personal data. Use masked examples.
- After any change run `python skills/wfx/wfx.py mb lint` and `wfx mb index --apply`.

## Never

- Never edit `index.json` or `00-index.md` by hand (generated).
- Never edit `.history/` (backups written by `wfx mb apply`).
- Never change the Memory Bank from inside a workflow step: propose the change (`wfx mb propose` / `wfx reflect learn`) and let a human approve it.
