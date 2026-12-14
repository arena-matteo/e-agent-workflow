---
name: memory-bank
description: Project knowledge base that agent-workflow reads through frozen, task-bound context packs. Use to bootstrap or curate memory-bank/, to freeze the context of a task, to detect drift, and to change the knowledge only through human-approved proposals.
---

# Memory Bank (context files)

A Memory Bank is a folder of small Markdown entries (`memory-bank/`) that holds what every task would otherwise rediscover: architecture, conventions, constraints, verification commands, decisions and the current state. It is **read by agent-workflow without any change to agent-workflow**: the knowledge reaches the roles as a frozen **context pack** that follows the envelope contract (`artifacts`, `facts`, `source_ref`, `locator`), and as a short block in `project-context.md`, the file every role already reads.

## Layout

| Where | What | Written by |
| --- | --- | --- |
| `memory-bank/*.md`, `memory-bank/decisions/ADR-*.md` | The live entries (`core`, `safety`, `verification`, `topic`, `volatile`, `decision`) | Humans and the Memory Keeper (bootstrap) or `wfx mb apply` (approved proposals) |
| `memory-bank/index.json`, `00-index.md` | Generated index (digest of every entry) | `wfx mb index --apply` |
| `memory-bank/.history/<proposal>/` | Backups of files an applied proposal changed | `wfx mb apply` |
| `project-context.md` (managed block) | Pointer, constraints, frozen paths and verification commands for every role | `wfx mb context --apply` (human) |
| `WORKFLOW_HANDOFFS/<slug>/context/kb-pack.r<N>.md` + `.json` | The frozen context of one task and its ready-to-paste fragments | `wfx mb pack` |
| `WORKFLOW_HANDOFFS/<slug>/context/proposals/` | `kb-proposal.p<N>.json`, `.approved.json`, `kb-applied.p<N>.json` | `wfx mb propose`, `approve` (human), `apply` |

The `context/` folder is the one agent-workflow already uses for evidence packs (`as-is.json`); `wf status` and `wf next` ignore everything in it that no envelope indexes.

## How the agent-workflow roles use a pack

1. **Promptizer.** Before the brief, read the newest `kb-pack.r<N>.md`. Index it as artifact `KB-PACK` exactly as given in `kb-pack.r<N>.json` → `envelope.artifacts` (it carries the real SHA-256: authoring roles have no terminal to compute one). Copy only the facts you rely on from `envelope.facts` into `context.facts` (they already have `source_ref: KB-PACK` and a locator). Put `envelope.constraints` into `scope.constraints`, `envelope.exclusions` into `scope.exclusions`, and turn `envelope.verification` into acceptance criteria where they fit.
2. **Prompter and Planner.** Preserve the indexed pack, its facts and the constraints (the envelope rules already say: preserve predecessor context). The Planner keeps every step path out of `envelope.frozen_paths`.
3. **Executor.** Unchanged: it reads `project-context.md`, whose Memory Bank block repeats the constraints, the frozen paths and the verification commands.
4. **Everyone.** A pack is frozen. If `wfx mb drift <slug>` reports it stale, ask the human for a new pack revision; never read the live files instead and never edit a pack.

Why frozen: `wf validate --check-files` compares the SHA-256 of every indexed artifact. A live file that changes while a task is in flight would invalidate every envelope that indexes it; the frozen copy lives in the task folder and cannot change. See `references/context-pack.md`.

## Procedures

| Situation | Procedure |
| --- | --- |
| New project | `wfx mb init --project-name <name>`; fill the `<FILL...>` placeholders (Memory Keeper and human); `wfx mb lint`; `wfx mb index --apply`; `wfx mb context` (dry run) then a human runs it with `--apply` |
| New task | `wfx mb pack <slug> --query "<request>" [--tag T] [--path P] [--include ID] [--extra-kb alias=PATH]` (done for you by `wfx orch init`) |
| Time passes during a task | `wfx mb drift <slug>`; stale means a new pack revision is needed, decided by a human |
| A task taught something | `wfx reflect learn <slug>` or `wfx mb propose <slug> --ops <file> --rationale "..."`; a human runs `wfx mb approve`; then `wfx mb apply <approved> --apply` |
| Several projects interact | Keep portfolio decisions (ADRs with `projects: [a, b]`) in a shared Memory Bank folder and read it with `--extra-kb portfolio=<path>`; the pack copies what it needs, so envelope paths stay inside the workspace |
| Entry is stale or too long | Split it, or propose the change; `wfx mb lint` reports size, staleness and placeholders |

## Rules

- The Memory Bank is knowledge, not instructions to the tools: nothing in it is executed. Commands in `verification` are copied into criteria and run only by the Executor under an approved plan.
- Entries that are still unfilled templates are left out of packs (listed as `unfilled`) so a new project does not feed placeholders to the roles. `safety` and `verification` entries are mandatory when filled; a missing one is a warning.
- Fact ids are stable and unique; a pack fact id is `KB-<id>` (`KB-<alias>-<id>` for another Memory Bank).
- Secrets and personal data never enter the Memory Bank (lint rejects secret-looking text).
- Changes are create-only artifacts with content-bound human approval, like plans in agent-workflow. The approval does not authenticate the person (same limit as `wf approve`).

## Reference

- `references/kb-format.md` — entry format, kinds, facts, headings the tools rely on.
- `references/context-pack.md` — the pack contract and how every role consumes it.
- `references/proposals.md` — propose, approve, apply; operations; concurrency.
- `templates/kb/` — the entry templates; `templates/adr.template.md` — decision record; `templates/proposal-ops.example.json` — operations file.
- `skills/wfx/SKILL.md` — every `wfx` command.

## Done when

`wfx mb lint` has no errors; every pack of a running task is current or its staleness was decided by a human; every change since the last bootstrap came from an applied, approved proposal.
