# Entry format reference

Everything `wfx mb lint`, `index` and `pack` rely on. An entry is one Markdown file below the Memory Bank folder (default `memory-bank/`); `00-index.md`, `index.json`, `proposals/` and every folder that starts with `.` are not entries.

## Front matter

```markdown
---
id: architecture
title: Architecture
kind: core
summary: Main modules, boundaries and data flow.
tags: [architecture, structure]
paths: [src/]
updated: 2026-12-11
---
```

| Key | Required | Rule |
| --- | --- | --- |
| `id` | yes | Lowercase letters, digits, `.`, `_`, `-`; unique in the Memory Bank. Decisions use `adr-<number>`. |
| `title` | yes | Shown in the index and in the pack heading. |
| `kind` | yes | `core`, `safety`, `verification`, `topic`, `volatile` or `decision` (see below). |
| `summary` | yes | One line, at most 200 characters. It is scored when a pack selects entries. |
| `updated` | yes | `YYYY-MM-DD`. `volatile` entries older than 30 days are reported (`--stale-days`). |
| `tags` | no | Lowercase words (`[a-z0-9-]`); a `--tag` of `wfx mb pack` selects entries by them. |
| `paths` | no | Project paths the entry describes (relative, no `..`); `--path` of `wfx mb pack` selects entries by overlap. |
| `status` | decisions | `proposed`, `accepted`, `superseded` or `rejected`. Only `accepted` decisions enter a pack by match. |
| `supersedes`, `superseded_by`, `projects`, `date`, `owner` | no | Free metadata; the first two are checked against existing ids. |

## Kinds

| Kind | Meaning | In a pack | Size limit |
| --- | --- | --- | --- |
| `core` | Durable facts every task needs: brief, architecture, conventions, stack | Always (unless `--lean`) | 150 lines |
| `safety` | Constraints (`SAFE-n`) and frozen paths. At most one entry | Always; mandatory | 150 lines |
| `verification` | Deterministic checks (`VER-n`). At most one entry | Always; mandatory | 150 lines |
| `topic` | Knowledge for some tasks (glossary, integrations) | When tags, paths or the query match | 300 lines |
| `volatile` | The present: active context, progress | Always (unless `--lean`) | 200 lines |
| `decision` | An architecture decision record | When `accepted` and matching | 200 lines |

An entry whose content lines are all `<FILL...>` placeholders is an **unfilled template**: it is never packed.

## Facts

A fact is a list item that starts with an id in brackets:

```markdown
- [ARCH-2] The exporter lives in src/exporter.py and has no third-party imports.
```

- Id = `PREFIX-number`: `[A-Z][A-Z0-9]{1,9}-[0-9]{1,4}` (for example `ARCH-2`, `SAFE-1`, `ADR7-1`). Unique across the Memory Bank, never reused.
- One line, no continuation. Lines inside code fences are not facts. A fact containing `<FILL` is skipped by packs.
- Prefix convention used by the templates: `BRIEF`, `ARCH`, `CONV`, `STACK`, `SAFE`, `VER`, `GLOS`; decisions use `ADR<number>`.

## Headings the tools rely on

| File | Heading | Used by |
| --- | --- | --- |
| `safety.md` | `Constraints` | constraints of the pack and of `project-context.md` |
| `safety.md` | any heading containing `Frozen` or `Protected`: a bullet per path, in backticks | `envelope.frozen_paths`, the orchestrator quality check, the evaluator signal `frozen-touched` |
| `verification.md` | facts written as ``- [VER-n] description: `command` -> expected result`` | `envelope.verification` (expected result containing `exit code N` also gives `match.exit_code`) |
| `conventions.md` | `Lessons learned`, `Conventions` | `wfx reflect learn` (learnings of type `lesson`, `convention`) |
| `safety.md` | `Constraints` | learnings of type `constraint` |
| `progress.md` | `Done`, `Known issues` | learnings of type `progress`, `issue` |
| `active-context.md` | `Recent changes` | learnings of type `context` |

If a project renames these headings, `wfx reflect learn` skips the learnings that cannot be placed and says so.

## Decision records

`templates/adr.template.md` has the shape of the agent-workflow THINK decision record (Decision Point, Options Evaluated, `Chosen: …`, Reopen Condition), so an approved THINK can be promoted to an ADR as it is. The decision itself is the fact `[ADR<n>-1]` under `Chosen`. Lifecycle: `proposed` → `accepted` → `superseded` (never deleted).

## What lint checks

Errors: missing front matter or required field, bad id, duplicate id, unknown kind, bad date, bad `paths`, duplicate fact id, decision without a valid status, more than one `safety` or `verification` entry, secret-looking text. Warnings: size over the limit, stale volatile entry, unresolved placeholders, summary over 200 characters, unknown `supersedes`, missing decision sections, `status` on a non-decision, missing or stale `index.json` / `00-index.md`. `--strict` turns warnings into errors.
