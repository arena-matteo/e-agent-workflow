---
name: wfx
description: Command-line reference of the agent-loop suite (Memory Bank, Evaluator-Optimizer, Orchestrator) that runs next to agent-workflow 2.x. Use to find the exact wfx command, its options, who may run it, the files it reads and writes, and its exit codes.
---

# wfx — tooling reference

`python skills/wfx/wfx.py <command>` (alias it as `wfx`; with the `github` layout the path is `.github/skills/wfx/wfx.py`). Python >= 3.9, standard library only; `pip install -r requirements.txt` adds `jsonschema`, needed to validate and to write the sidecars (as for `wf validate`). `wfx <command> -h` prints the exact options. Exit codes: 0 ok, 1 findings or a failed verification, 2 blocked or usage error.

wfx never imports agent-workflow code: it finds `wf.py` (`--wf`, `WF_PY`, the project's `skills/agent-workflow/`, `.github/skills/…`, `.claude/skills/…`, or the template folder next to the suite) and calls its public commands (`wf status --json`, `wf next --json`, `wf validate`) as a child process with `PYTHONDONTWRITEBYTECODE` set. Every file wfx writes is create-only (LF newlines), except the generated Memory Bank index, the `project-context.md` block and the entries an approved proposal changes.

Common options: `--root DIR` (default: the nearest project root, same rule as `wf`), `--kb-dir DIR` (Memory Bank folder, default `memory-bank`), `--wf PATH`, `--json` (machine-readable output, where listed).

## Environment

| Variable | Effect |
| --- | --- |
| `WF_PY` | Path of agent-workflow's `wf.py` |
| `WFX_APPROVER` / `WF_APPROVER` | Default name recorded by approvals, decisions and applied records (else the OS user) |
| `WFX_MAX_ITERATIONS` | Default iteration limit of the gate and the orchestrator (default 3) |

## Who runs what

| Command | Purpose | Run by |
| --- | --- | --- |
| `wfx doctor` | Environment check: python, jsonschema, contracts, agent-workflow version, Memory Bank lint, installed pieces | anyone |
| `wfx validate <file>…` | Schema + consistency check of any wfx sidecar (digests of indexed files, review rules, proposal approval) | anyone |
| `wfx render-agents --harness copilot [--source DIR] [--out DIR]` | Render the wfx agent files for the Copilot harness (tool aliases, no handoffs); dry run unless `--out` | human |
| `wfx mb init [--project-name N]` | Create the template entries (never overwrites) | human / Memory Keeper |
| `wfx mb lint [--strict] [--stale-days N] [--extra-kb [A=]PATH]` | Check entries; exit 1 on errors | anyone |
| `wfx mb index [--apply]` | Regenerate `index.json` and `00-index.md` (dry run unless `--apply`) | human / Memory Keeper |
| `wfx mb pack <slug> [--query Q] [--tag T] [--path P] [--include ID] [--extra-kb [A=]PATH] [--lean] [--budget N] [--max-facts N]` | Freeze the task's context under `WORKFLOW_HANDOFFS/<slug>/context/` | Memory Keeper / human |
| `wfx mb drift <slug>` | Compare the latest pack with the live Memory Bank; exit 1 when stale | anyone |
| `wfx mb context [--file F] [--apply]` | Render the Memory Bank block of `project-context.md` (dry run unless `--apply`) | **human** (`--apply`) |
| `wfx mb propose <slug> --ops F --rationale T [--author A] [--origin review\|report\|manual=P] [--evidence P]` | Write a create-only proposal | Memory Keeper / Optimizer |
| `wfx mb approve <proposal> [--approver N] [--statement T] [--confirm DIGEST8] [--source-ref R]` | Approve exactly that content | **human only** |
| `wfx mb apply <proposal> [--apply] [--rebase]` | Apply an approved proposal (dry run unless `--apply`) | Memory Keeper |
| `wfx reflect dossier <slug>` | Build the review dossier of a delivered task | Evaluator / human |
| `wfx reflect gate <slug> [--max-iterations N]` | Recommend `ACCEPT`, `ACCEPT_WITH_RESERVATIONS`, `ITERATE`, `ESCALATE`, `RE-REVIEW` (exit 0 only for `ACCEPT*`) | anyone |
| `wfx reflect seed <slug> [--include-minor]` | Turn open findings into a change seed | Optimizer |
| `wfx reflect learn <slug> [--author A]` | Turn review learnings into a Memory Bank proposal | Optimizer / Memory Keeper |
| `wfx orch init <slug> (--request T \| --request-file F) [--query Q] [--tag T] [--path P] [--no-pack] [--actor A]` | Open the loop; freeze the Memory Bank context when there is one | human / Orchestrator |
| `wfx orch optimize <slug> [--objective T] [--task-class C] [--allow P] [--exclude T] [--constraint T] [--accept 'CMD => EXPECTED'] [--accept-observation 'COND => RESULT'] [--non-goal T] [--assumption T] [--question T] [--from-seed P] [--packet F] [--author A] [--force]` | Prompt optimizer: write the optimized request packet | Orchestrator |
| `wfx orch status <slug>` / `wfx orch next <slug>` | Derived loop state / who acts next with the exact text | anyone |
| `wfx orch decide <slug> accept\|iterate\|escalate\|stop --reason T [--accept-reservations] [--override]` | Record the outcome of the evaluation gate | **human** |
| `wfx orch iterate <slug>` | Start the next iteration from the change seed | human / Orchestrator (after the decision) |
| `wfx orch accept-reservations <slug> --reason T` | Record the acceptance of a change certificate's reservations | **human** |
| `wfx orch kb-update <slug> applied\|rejected\|deferred [--reason T]` | Record what happened to the Memory Bank update | human / Orchestrator |
| `wfx orch close <slug> --outcome accepted\|stopped\|escalated --reason T [--skip-memory]` | Close the loop | **human** |

Agents must never run the **human** commands marked above, nor `wf approve`: they record decisions and approvals. The agent files say so; the optional agent-workflow guard hook denies `wf approve` (rule R1) but does not know the wfx commands. If you need the same enforcement, add a second repository-level hook of your own that matches `wfx mb approve`, `wfx orch decide|close|accept-reservations` and `wfx mb context --apply`; do not edit agent-workflow's guard.

## Files

| Path | Written by | Contract (`skills/wfx/contracts/`) |
| --- | --- | --- |
| `memory-bank/index.json` | `mb index` | `kb-index` |
| `WORKFLOW_HANDOFFS/<slug>/context/kb-pack.r<N>.json` (+ `.md`) | `mb pack` | `kb-pack` |
| `WORKFLOW_HANDOFFS/<slug>/context/proposals/kb-proposal.p<N>[.approved].json` | `mb propose`, `mb approve` | `kb-proposal` |
| `WORKFLOW_HANDOFFS/<slug>/context/proposals/kb-applied.p<N>.json` | `mb apply` | `kb-applied` |
| `WORKFLOW_HANDOFFS/<slug>/reflection/dossier.r<N>.json` (+ `.md`) | `reflect dossier` | `review-dossier` |
| `WORKFLOW_HANDOFFS/<slug>/reflection/review[.<lens>].r<N>.json` | Evaluator | `review` |
| `WORKFLOW_HANDOFFS/<slug>/reflection/change-seed.r<N>.json` (+ `.md`) | `reflect seed` | `change-seed` |
| `WORKFLOW_HANDOFFS/<slug>/orchestration/request.r<N>.json` (+ `.md`) | `orch optimize` | `request-packet` |
| `WORKFLOW_HANDOFFS/<slug>/orchestration/events/<seq>-<type>.json` | `orch …` | `loop-event` |

Every contract has `kind` and `version`; a change that breaks a reader raises the version of that kind only. Contracts are independent of the agent-workflow schema version.

## Tests

`python -m unittest discover -s skills/wfx/tests` from the project root (or `-s tests` from this folder). The unit tests need nothing else. The integration tests drive the real agent-workflow command line in a scratch project (they are skipped when `wf.py` or `jsonschema` is not found; set `WF_PY` to point at it), never write into the agent-workflow folder (when it is the template folder, the run compares its digest before and after) and take a few minutes. `test_package.py` checks the distributed package — front matter, links, tables, every documented command and option, the example project — and skips itself when it is not run from the suite folder.
