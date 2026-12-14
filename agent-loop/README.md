# Agent Loop 1.0 — Memory Bank, Evaluator–Optimizer and Orchestrator for agent-workflow 2.x

A companion suite for the agent-workflow method (2.0.x). It adds three templates and one small command line **around** agent-workflow and changes nothing inside it: no file of agent-workflow is edited, no code of it is imported, no schema of it is extended.

```mermaid
flowchart LR
    REQ([raw request]) --> ORCH
    KB[("Memory Bank<br/>memory-bank/")] -->|frozen context pack| ORCH
    ORCH["Orchestrator<br/>+ prompt optimizer"] -->|optimized request| AW
    subgraph AW["agent-workflow 2.x (unchanged)"]
        direction LR
        PZ[Promptizer] --> PR[Prompter] --> PL[Planner] --> EX[Executor]
    end
    AW -->|delivered task| EV["Evaluator<br/>dossier + review"]
    EV --> GATE{{"gate + human decision"}}
    GATE -->|iterate: change seed| ORCH
    GATE -->|accept: learnings| OPT["Optimizer<br/>proposal"]
    OPT -->|human-approved update| KB
```

Every arrow is a file. Every decision that matters (plan approval, accept/iterate, knowledge update, close) is a human gate.

## The three templates

| Template | Pattern | What it does | Files |
| --- | --- | --- | --- |
| **Memory Bank** | Memory Bank / context files | Keeps the project's knowledge in small Markdown entries and gives every task a frozen, digest-verified **context pack** whose `artifacts` / `facts` / `constraints` are ready to paste into agent-workflow envelopes | `agents/memory-keeper.agent.md`, `instructions/memory-bank.instructions.md`, `skills/memory-bank/` |
| **Reflection Loop** | Evaluator–Optimizer / Reflection | Reads what agent-workflow delivered (a **dossier**), reviews code and tests against the approved criteria, recommends accept / iterate / escalate, turns open findings into a **change seed** for the agent-workflow change path and learnings into Memory Bank proposals | `agents/evaluator.agent.md`, `agents/optimizer.agent.md`, `instructions/reflection.instructions.md`, `skills/reflection-loop/` |
| **Orchestrator** | Orchestrator–Workers + integrated prompt optimizer | One entry point: optimizes the raw request into a request packet for the Promptizer, derives where the loop stands, says **who acts next with the exact text to paste**, records the human decisions | `agents/orchestrator.agent.md`, `instructions/orchestration.instructions.md`, `skills/orchestrator/` |
| **wfx** | shared tooling | Python command line (standard library; `jsonschema` to validate) and the nine JSON contracts that connect the pieces | `skills/wfx/` |

Each template stands alone: you can use only the Memory Bank, or only the review loop on tasks that agent-workflow already delivered. The Orchestrator is what chains them.

## Why it does not disturb agent-workflow

1. **Public interface only.** `wfx` runs `wf status --json`, `wf next --json` and `wf validate` as child processes. It never imports agent-workflow code, so an upgrade of agent-workflow cannot break an import.
2. **Sidecar artifacts.** Everything new lives in `context/`, `reflection/` and `orchestration/` inside the task folder, plus `memory-bank/` in the project. `wf status` and `wf next` ignore those files unless an envelope indexes them. Every file is create-only, revisioned (`r<N>`) and has a JSON Schema.
3. **Knowledge enters as an indexed artifact with a real SHA-256.** The context pack is a frozen copy inside the task folder. `wf validate --check-files` keeps working, and the digest a human approves on a plan covers the pack that informed it.
4. **Humans keep the gates.** Autonomy level 0: nothing launches automatically; `wfx orch next` prints the text, a person or a handoff button launches the next role.
5. **State is derived, not stored.** Anyone with the files gets the same answer from `wfx orch status`. That is what makes it usable by a remote team (see [ARCHITECTURE.md](./ARCHITECTURE.md#12-remote-teams-and-concurrency)).

## Quickstart

From the project root, with agent-workflow already adopted (`wf adopt`) and the suite's `agents/`, `instructions/`, `skills/` copied next to it ([INTEGRATION_GUIDE.md](./INTEGRATION_GUIDE.md)):

```text
python skills/wfx/wfx.py doctor
python skills/wfx/wfx.py mb init --project-name "Report tool"
#   fill memory-bank/*.md (the Memory Keeper agent, or you), then
python skills/wfx/wfx.py mb lint
python skills/wfx/wfx.py mb index --apply
python skills/wfx/wfx.py orch init report-export --request "Add a CSV export to the report tool"
python skills/wfx/wfx.py orch next report-export
```

`orch init` opens the loop and freezes the Memory Bank context of the task. `orch next` then always answers the same three questions: which phase, which worker, and **the exact text** to paste to that worker. Follow it until it says `closed`:

| Phase | Worker | What happens |
| --- | --- | --- |
| `optimize` | Orchestrator | Raw request → optimized request packet (objective, scope, constraints from the Memory Bank, checkable acceptance hints) |
| `workflow` | Promptizer → Prompter → Planner → **human approves** → Executor | The unchanged agent-workflow chain, now fed with the packet and the pack |
| `evaluate` | Evaluator | `wfx reflect dossier`, then a review of code, tests and criteria |
| `decide` | **Human** | `wfx orch decide <slug> accept\|iterate\|escalate\|stop --reason "…"` |
| `improve` / `next-iteration` | Optimizer / human | Change seed → a new iteration through the agent-workflow change path |
| `memory-update` | Memory Keeper / **human** | Learnings → proposal → human approval → applied to the Memory Bank |
| `close` | **Human** | `wfx orch close <slug> --outcome accepted\|stopped\|escalated --reason "…"` |

A complete, real run (two iterations, one defect found and fixed, one decision recorded in the Memory Bank) is in [INTEGRATED_LOOP_EXAMPLE.md](./INTEGRATED_LOOP_EXAMPLE.md); its files are in `examples/demo-project/`.

## Human gates

| Gate | Command | Run by |
| --- | --- | --- |
| Approve a plan revision | `wf approve WORKFLOW_HANDOFFS/<slug>/plan.r<N>.json` | the human, own terminal |
| Accept, iterate, escalate or stop | `wfx orch decide <slug> <outcome> --reason "…"` | the human |
| Accept the reservations of a change certificate | `wfx orch accept-reservations <slug> --reason "…"` | the human |
| Approve a Memory Bank change | `wfx mb approve <proposal> --statement "…"` | the human |
| Write the Memory Bank block into `project-context.md` | `wfx mb context --apply` | the human |
| Close the loop | `wfx orch close <slug> --outcome … --reason "…"` | the human |

The agent files tell agents never to run these. agent-workflow's optional guard hook denies `wf approve` but does not know the `wfx` commands; if you want the same enforcement, add a hook of your own ([INTEGRATION_GUIDE.md](./INTEGRATION_GUIDE.md#hooks)).

## What is verified, and what is not

- `skills/wfx/tests/` holds unit tests for every module, a **full-loop integration test against the real `wf` 2.0.0** (Memory Bank → orchestrated agent-workflow chain → review → iteration 2 through the change path → accept → Memory Bank update → close) and consistency tests of this package (front matter, links, tables, every documented command and option exists).
- The integration tests prove that `wf status` / `wf next` are unchanged by the suite's files, that the frozen pack survives live Memory Bank edits but not tampering, that everything an envelope indexes is required by `wf validate --check-files`, and that the agent-workflow template tree is byte-identical before and after the run.
- Installing the suite's files next to agent-workflow's was probed with `wf adopt`, `wf doctor`, `wf upgrade`, `wf uninstall` and `wf render-agents`: see [INTEGRATION_GUIDE.md](./INTEGRATION_GUIDE.md#what-wf-does-with-these-files).

Limits you should know:

- The agent roles are language models: the tests check the contracts around them (files, schemas, gates), not the quality of their judgement. The integration test plays the roles with deterministic stand-ins.
- Approvals (`wf approve`, `wfx mb approve`, `wfx orch decide`) record who and what, and are bound to the exact content, but nothing authenticates the person — the same limit agent-workflow documents.
- The change-certification branch (`certify`, `reservations`) follows `wf status --json`; it is covered by unit tests with a faked status, not end-to-end with agent-workflow's `certify_change.py`.
- The full test suite passes on Python 3.9 and 3.12 (Windows) against agent-workflow 2.0.0, including the integration tests that drive the real `wf`; other platforms and agent-workflow versions are untested. `wfx doctor` refuses other agent-workflow major versions.
- `wfx render-agents` supports the Copilot harness; the shipped agent files use the local harness tool names.

## Contents

| Path | What |
| --- | --- |
| `agents/` | `memory-keeper`, `evaluator`, `optimizer`, `orchestrator` |
| `instructions/` | scoped instructions for `memory-bank/**`, reviews, orchestration |
| `skills/memory-bank/`, `skills/reflection-loop/`, `skills/orchestrator/` | the three methods: procedure, references, templates |
| `skills/wfx/` | the command line, the nine contracts (`contracts/`), the tests |
| `examples/demo-project/` | a real, validated run of the whole loop |
| [ARCHITECTURE.md](./ARCHITECTURE.md) | design, contracts, invariants, limits |
| [INTEGRATION_GUIDE.md](./INTEGRATION_GUIDE.md) | install, `.gitattributes`, hooks, teams, verification |
| [INTEGRATED_LOOP_EXAMPLE.md](./INTEGRATED_LOOP_EXAMPLE.md) | the loop walked through with real artifacts |
| [CHANGELOG.md](./CHANGELOG.md) | versions |
| [LEGGIMI.md](./LEGGIMI.md) | riepilogo in italiano |

Requirements: Python 3.9+; `pip install -r requirements.txt` (`jsonschema`, the same dependency agent-workflow uses to validate).
