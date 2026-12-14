# Changelog

All notable changes to the agent-loop suite. Versions follow semantic versioning; the contracts (`skills/wfx/contracts/`) carry their own `version` and change independently.

## [Unreleased]

### Fixed

- `wfx` found `agent-workflow` next to the suite only in folders named `agent-workflow2*`; a folder named `agent-workflow` (as in the e-agent-workflow repository) is found too.
- On Windows, a root spelled with short 8.3 names (or reached through a symlink): `wf.py` was not looked up in the project folders and `wfx mb context` reported an absolute path instead of the project-relative one.

## [1.0.0] - 2026-12-11

First release. Companion suite for agent-workflow 2.0.x; nothing inside agent-workflow is changed.

### Added

- **Memory Bank** template: entry format (front matter, kinds, `[ID-n]` facts), nine entry templates and an ADR template, `wfx mb init | lint | index | pack | drift | context | propose | approve | apply`, frozen **context packs** (`kb-pack`) with ready-to-paste `artifacts`, `facts`, `constraints`, `exclusions`, `frozen_paths` and `verification`, drift detection, the managed block of `project-context.md`, optimistic-concurrency proposals with content-bound human approval, backup, lint and rollback, read-only extra Memory Banks for portfolio knowledge.
- **Reflection Loop** (Evaluator–Optimizer) template: review **dossier** built from the delivered task through the public `wf` interface (criteria trace, delivered files, integrity, change assurance, Memory Bank constraints, signals), review contract with verdict rules, rubric and lenses, **gate** (`ACCEPT`, `ACCEPT_WITH_RESERVATIONS`, `ITERATE`, `ESCALATE`, `RE-REVIEW`) with iteration limit and progress detection, **change seed** for the agent-workflow change path, learnings mapped to Memory Bank proposals.
- **Orchestrator** template (Orchestrator–Workers) with an integrated **prompt optimizer**: request packet with deterministic quality checks, derived loop state, `orch next` (who acts next, with the exact text), event ledger of human decisions, iteration through the change path, bounded and escalating loop.
- **wfx** command line (standard library; `jsonschema` to validate), nine JSON Schemas, `wfx doctor`, `wfx validate`, `wfx render-agents --harness copilot`.
- Agents `Memory Keeper`, `Evaluator`, `Optimizer`, `Orchestrator`; three scoped instruction files; skills `memory-bank`, `reflection-loop`, `orchestrator`, `wfx`.
- Test suite: unit tests per module, a full-loop integration test against the real agent-workflow command line, package consistency tests (front matter, links, tables, documented commands and options), validation of the shipped example with the real `wf validate --check-files`.
- `examples/demo-project/`: a real run of the whole loop (two iterations, a defect found and fixed, a decision recorded in the Memory Bank).

### Known limits

- The change-certification branch (`certify`, `reservations`) is covered by unit tests with a faked `wf status`, not end-to-end with agent-workflow's `certify_change.py`.
- The full test suite passes on Python 3.9 and 3.12 (Windows) against agent-workflow 2.0.0; other platforms and agent-workflow versions are untested.
- Approvals record a name and a statement bound to the exact content; they do not authenticate people (same as `wf approve`).
- `wfx render-agents` supports the Copilot harness only.
