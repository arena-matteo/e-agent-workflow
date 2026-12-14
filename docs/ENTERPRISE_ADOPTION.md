# Enterprise Adoption Guide

> [!WARNING]
> **Alpha.** Use this guide to plan a **pilot**, not an organisation-wide rollout. The stack has not been validated in production enterprise environments; see [ALPHA_STATUS.md](./ALPHA_STATUS.md).

This guide is for engineering managers, platform teams, security and compliance officers who want to introduce AI coding agents under governance using e-agent-workflow. It covers the operating model, repository controls, the security model, how the artifacts support compliance, a pilot plan and the main risks.

---

## 1. Operating model

### Separation of duties

The stack separates **who proposes**, **who approves**, **who executes** and **who accepts**:

| Activity | Performed by | Controlled by |
| --- | --- | --- |
| Shape the request | Orchestrator agent (prompt optimizer) | Loop owner reviews the request packet |
| Specify the work | Promptizer and Prompter agents | Loop owner reviews brief and prompt |
| Plan the work | Planner agent | **Plan approver** (`wf approve`) |
| Change the code | Executor agent, one approved step at a time | Deterministic check per step, evidence stored |
| Review the delivery | Evaluator agent(s), optional human reviewers | **Decision maker** (`wfx orch decide`) |
| Change the shared knowledge | Optimizer / Memory Keeper agents | **Knowledge curator** (`wfx mb approve`) |
| Close the change | — | **Decision maker** (`wfx orch close`) |

### RACI per task

R = responsible, A = accountable, C = consulted, I = informed.

| Step | Requester | Loop owner | Plan approver | Decision maker | Knowledge curator | Security / QA |
| --- | --- | --- | --- | --- | --- | --- |
| Request and optimization | C | R/A | I | I | — | — |
| Brief, prompt, plan | C | R | A | I | — | C (HIGH risk) |
| Plan approval | I | C | R/A | I | — | C (HIGH risk) |
| Execution | I | R | I | — | — | — |
| Review and gate | I | R | — | A | — | R (lens reviews) |
| Iterate / accept decision | C | C | — | R/A | — | C |
| Memory Bank update | — | C | — | I | R/A | C |
| Close | I | C | — | R/A | I | I |

Small teams can merge roles, but **the plan approver and the person who drives the Executor should differ** for changes classified HIGH risk.

## 2. Repository controls

The tools record *who said what* but do not authenticate anyone. Authentication and authorisation come from your source-control platform. Recommended controls:

| Control | Purpose |
| --- | --- |
| Protected branches, pull request required, no force push | Artifacts and code reach shared branches only through review; history cannot be rewritten |
| `CODEOWNERS` on `memory-bank/**` | Knowledge changes need the curators' review on top of the in-tool approval |
| `CODEOWNERS` on `WORKFLOW_HANDOFFS/*/plan.*.approved.json` and `**/events/**` | Approvals and decisions are reviewed by the accountable people |
| `CODEOWNERS` on `agents/`, `instructions/`, `skills/` | The method itself changes only through its own governed task |
| Required CI: `wf validate --check-files` on changed task folders, `wfx validate` on sidecars | Broken or tampered artifacts block the merge |
| `.gitattributes`: `WORKFLOW_HANDOFFS/** text eol=lf` | Digests stay valid on every platform |
| Commit signing (optional) | Strengthens identity of who committed an approval file |
| Secret scanning and push protection | Defence in depth: the tools also refuse secret-looking text in requests, reviews and the Memory Bank |

Example `CODEOWNERS`:

```text
/memory-bank/                                   @org/architecture-council
/WORKFLOW_HANDOFFS/*/plan.*.approved.json       @org/tech-leads
/WORKFLOW_HANDOFFS/*/orchestration/events/      @org/tech-leads
/agents/  /instructions/  /skills/              @org/platform-team
```

### Enforcing human-only commands at tool level

agent-workflow ships an optional guard hook (`wf adopt --with-hooks`, preview) that denies `wf approve` and other human-only operations to agents. It does not know the `wfx` gates. Add a hook of your own (do not edit the core's) that denies command lines matching:

```text
wfx mb approve | wfx orch decide | wfx orch close | wfx orch accept-reservations | wfx mb context --apply
```

whatever path is used to call `wfx.py`.

## 3. Security model

| Area | Behaviour |
| --- | --- |
| Network | The tools make no network calls. Only your AI tool talks to its model provider |
| Code execution | `wfx` never runs project commands; checks run only through the core Executor, under a plan a human approved and read |
| Subprocesses | Only `wf.py`, with fixed arguments, without a shell, with a timeout |
| Paths | Every recorded path is workspace-relative and validated (no absolute paths, drive letters or `..`) |
| Writes | Create-only files use exclusive create; replaced files are written atomically; Memory Bank changes are backed up and rolled back on lint failure |
| Secrets | Secret-looking text is refused by `mb lint`, `mb propose`, the review validator, `orch init` and the optimizer's `no-secrets` check. This is a heuristic, not a DLP system |
| Prompt injection | Memory Bank entries and retrieved content are treated as data; the MCP Agent treats retrieved content as untrusted. Agents remain language models: review their output |
| Identity | Names are recorded, not authenticated: use repository access controls |
| Data in prompts | The method forbids credentials, tokens and unmasked personal or financial identifiers in prompts and persistent records; enforce it with review and secret scanning |

Your AI tool's own data handling (retention, training, region) is outside the scope of this stack: assess it separately with your provider.

## 4. Compliance support

e-agent-workflow is **not certified** against any standard and does not make a project compliant by itself. Its artifacts can, however, serve as evidence for typical change-management and SDLC controls:

| Control objective (generic) | Evidence produced |
| --- | --- |
| Changes are authorised before implementation | `plan.rN.approved.json` with approver, statement, timestamp and digest of the plan content |
| Changes are tested | per-step check evidence and `report.<step>.rN.json`; regression baseline and post-change runs for late changes |
| Changes are reviewed | `reflection/review[.<lens>].rN.json`, gate recommendation, human decision event |
| Traceability requirement → change → test | criteria trace in the dossier: criterion → check → step → result |
| Segregation of duties | distinct human gates; approver names in approvals and events; repository code owners |
| Change history is complete and immutable | create-only revisioned files, committed; protected branches |
| Knowledge and standards are applied | frozen context pack indexed in the brief with its digest; `mb drift` |
| Emergency / late changes are controlled | change path with impact analysis, new plan revision and quality certificate |

Map these to your own framework (internal controls, ISO/IEC 27001 change management, SOC 2 change-management criteria, sector regulations) with your compliance team.

## 5. Pilot plan

| Phase | Duration (indicative) | Activities | Exit criteria |
| --- | --- | --- | --- |
| 0. Preparation | 1 week | Choose a non-critical repository and a small team (3–6 people); assign roles; set up branch protection and CODEOWNERS; install the stack in a branch | `wf doctor` and `wfx doctor` clean; CI validating artifacts |
| 1. Knowledge | 1 week | Bootstrap the Memory Bank with the Memory Keeper; review it like code; write `safety.md` and `verification.md` carefully | `wfx mb lint` clean; curators approved the content |
| 2. First loops | 2–3 weeks | 5–10 small and medium tasks through the full loop; at least one iteration and one late change | Every task closed with a complete folder; no artifact manually edited |
| 3. Review | 1 week | Retrospective: time per loop, rework avoided, defects caught by the gate, friction points, audit walk-through of 2 tasks | Go / no-go and list of adaptations |
| 4. Extension | — | More teams, portfolio Memory Bank, custom hooks, CI integration | Agreed per organisation |

### Suggested metrics

- lead time per loop and per phase (from the event timestamps);
- iterations per task and share of tasks accepted at the first gate;
- findings per review lens; defects found after acceptance;
- Memory Bank proposals approved / rejected; drift occurrences;
- time spent by approvers per plan (to calibrate plan size).

`wf status` and `wfx orch status --json` give machine-readable data for these.

## 6. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| **Alpha maturity**: bugs, breaking changes in formats | Pilot only; pin a release (the submodule commit); read the changelogs before upgrading; keep the test suites in CI |
| Approval fatigue: approvers rubber-stamp plans | Keep plans small; use LOW-risk batches for trivial steps; rotate approvers; sample audits |
| Memory Bank becomes stale or bloated | `mb drift`, `mb lint` size checks, volatile entries, curators reviewing proposals like code |
| Over-trust in agent reviews | Lenses plus human reviewers for HIGH-risk changes; the gate is a recommendation, a person decides |
| Identity spoofing in approval files | Repository access controls, CODEOWNERS, optional commit signing |
| Line-ending conversions break digests | `.gitattributes` rule; CI validation |
| Tool lock-in | Plain Markdown agents and JSON artifacts; standard-library Python; MIT license |
| Context window limits on large codebases | Context budget rules (hand over at 50%, stop at 60%), lean packs (`mb pack --lean --budget`), one step per session |

## 7. Upgrades and versioning

- The core and the extensions are versioned independently (`agent-workflow/VERSION`, `agent-loop/VERSION`); the extensions' contracts carry their own `kind` and `version`.
- This repository pins the core as a **git submodule**: updating the pointer is a reviewed change (`chore/` branch, pull request, CI).
- After any upgrade: `wf doctor`, `wfx doctor`, both test suites, and `wf validate --check-files` on tasks in flight.
- Never rewrite or delete committed task folders to "clean up" after an upgrade: old artifacts stay valid (schema 1.0 remains supported by the core).
