# e-agent-workflow — Enterprise Agent Workflow

> [!WARNING]
> **Alpha software, not yet thoroughly tested.** This repository is an early, experimental release. Its contracts, commands and file formats may change without notice between versions, and it has **not** been validated in a production enterprise environment. Read [What is verified and what is not](#what-is-verified-and-what-is-not) before using it on real projects, and run it first on a pilot project you can afford to throw away.

**e-agent-workflow** is a governance layer for AI-assisted software development in **enterprise settings**: organisations where changes made with AI coding agents must be **planned, approved by accountable people, verified with evidence, reviewed, traceable after the fact, and grounded in shared project knowledge** — across teams, sessions and machines.

It combines two pieces:

| Component | Version | What it brings | Status |
| --- | --- | --- | --- |
| [**agent-workflow**](https://github.com/arena-matteo/agent-workflow) (git submodule in `agent-workflow/`) | 2.0.0 | The core method: Promptizer → Prompter → Planner → **human approval** → Executor, one verified step at a time, content-bound approvals, audit trail, change assurance, install engine (`wf`) | More mature core, also young |
| [**agent-loop**](./agent-loop/README.md) (in `agent-loop/`) | 1.0.0 | Enterprise extensions **around** the core, without modifying it: a **Memory Bank** (governed project knowledge), a **Reflection Loop** (Evaluator–Optimizer review gate) and an **Orchestrator** (single entry point, prompt optimizer, who-acts-next), plus the `wfx` command line | **Alpha** |

```mermaid
flowchart LR
    REQ([Business request]) --> ORCH
    KB[("Memory Bank<br/>governed knowledge")] -->|frozen, digest-verified context pack| ORCH
    ORCH["Orchestrator<br/>+ prompt optimizer"] -->|optimized request| AW
    subgraph AW["agent-workflow 2.x (unchanged core)"]
        direction LR
        PZ[Promptizer] --> PR[Prompter] --> PL[Planner] --> HA{{Human approves plan}} --> EX[Executor]
    end
    AW -->|delivered task + evidence| EV["Evaluator<br/>dossier + review"]
    EV --> GATE{{"Human decision<br/>accept / iterate / escalate / stop"}}
    GATE -->|iterate: change seed| ORCH
    GATE -->|accept: learnings| OPT["Optimizer<br/>proposal"]
    OPT -->|human-approved update| KB
```

Every arrow is a file in the repository. Every decision that matters is a **named human gate**.

## Why "enterprise"

A single developer can supervise an AI agent in a chat. An organisation cannot rely on that. Enterprise teams typically need:

| Enterprise need | How e-agent-workflow addresses it |
| --- | --- |
| **Accountability**: who decided what, on which exact content | Plan approval (`wf approve`) and Memory Bank approval (`wfx mb approve`) record the approver and a SHA-256 digest of the reviewed content; loop decisions are recorded as events |
| **Segregation of duties** | Roles are separate agents; humans hold the gates (approve, decide, close); agents are instructed never to run human-only commands, and optional guard hooks can enforce it |
| **Auditability** | Briefs, prompts, plans, approvals, step reports, evidence, reviews, decisions and knowledge updates are versioned JSON/Markdown files committed with the code |
| **Change management** | Late fixes and change requests follow a change path with regression baseline, post-change run and a quality certificate; iterations re-enter the same governed chain |
| **Shared, governed knowledge** | The Memory Bank keeps architecture, conventions, safety constraints and verification commands; it changes only through approved proposals, and each task gets a frozen copy |
| **Quality gate before acceptance** | The Evaluator reviews delivered work against the approved criteria (with lenses such as security, tests, architecture); a gate recommends accept / iterate / escalate; a human decides |
| **Distributed teams** | State is derived from files, not stored in a chat or a server: anyone with the repository computes the same "where are we, who acts next" |
| **Tool and vendor neutrality** | Plain Markdown agents and skills; Python standard-library tooling; works with any AI tool that loads custom agents/instructions/skills |

## Who it is for

- Engineering organisations introducing AI coding agents under **governance, compliance or audit** constraints (regulated industries, internal controls, ISO/SOC-style change management).
- Platform / DevEx teams that want a **repeatable, reviewable process** for AI-assisted changes across many repositories.
- Tech leads who need **multi-person review** of AI work and a **knowledge base** that does not drift silently.

It is **not** a replacement for your CI/CD, code review, identity provider or ticketing system: it produces artifacts that plug into them.

## Documentation

| Document | Content |
| --- | --- |
| [docs/USER_GUIDE.md](./docs/USER_GUIDE.md) | **Start here.** Concepts, installation, a complete governed loop step by step, every human gate, commands, troubleshooting |
| [docs/ENTERPRISE_ADOPTION.md](./docs/ENTERPRISE_ADOPTION.md) | Rolling it out in an organisation: roles and RACI, repository controls, compliance mapping, security model, pilot plan, risks |
| [docs/ALPHA_STATUS.md](./docs/ALPHA_STATUS.md) | What "alpha" means here: what is tested, what is not, known limits, how to report problems |
| [agent-loop/README.md](./agent-loop/README.md) | Reference of the enterprise extensions (Memory Bank, Reflection Loop, Orchestrator, `wfx`) |
| [agent-loop/ARCHITECTURE.md](./agent-loop/ARCHITECTURE.md) | Design principles, contracts, invariants, security, remote teams |
| [agent-loop/INTEGRATION_GUIDE.md](./agent-loop/INTEGRATION_GUIDE.md) | Installing the extensions next to agent-workflow, hooks, verification |
| [agent-loop/INTEGRATED_LOOP_EXAMPLE.md](./agent-loop/INTEGRATED_LOOP_EXAMPLE.md) | A real recorded run of the whole loop |
| [agent-workflow/README.md](https://github.com/arena-matteo/agent-workflow#readme) | The core method and its own user guide |
| [CONTRIBUTING.md](./CONTRIBUTING.md) | How this repository is developed (branches, commits, releases) |
| [SECURITY.md](./SECURITY.md) | How to report a vulnerability privately |

## Quick start

Requirements: Python **3.9+** (3.11+ recommended), `git`, an AI tool that loads custom agents / instructions / skills.

```sh
# 1. Get the stack (the core comes as a submodule)
git clone --recurse-submodules https://github.com/arena-matteo/e-agent-workflow.git
cd e-agent-workflow
python -m pip install -r agent-loop/requirements.txt      # jsonschema, used to validate

# 2. Install the core method into your project (dry run first, then apply)
cd /path/to/your-project
python /path/to/e-agent-workflow/agent-workflow/skills/agent-workflow/wf.py adopt --layout template
python /path/to/e-agent-workflow/agent-workflow/skills/agent-workflow/wf.py adopt --layout template --apply

# 3. Install the enterprise extensions next to it (root layout)
for folder in agents instructions skills; do cp -R /path/to/e-agent-workflow/agent-loop/$folder/. ./$folder/; done
python skills/wfx/wfx.py doctor

# 4. Bootstrap the Memory Bank, then open the first governed loop
python skills/wfx/wfx.py mb init --project-name "My service"
#    fill memory-bank/*.md (with the Memory Keeper agent), review it, then:
python skills/wfx/wfx.py mb lint
python skills/wfx/wfx.py mb index --apply
python skills/wfx/wfx.py orch init first-task --request "Describe the change in plain language"
python skills/wfx/wfx.py orch next first-task            # who acts next, with the exact text to paste
```

Then follow `orch next` until the loop is `closed`. The full walkthrough is in the [user guide](./docs/USER_GUIDE.md).

## What is verified and what is not

**Verified** (by automated tests in this repository):

- the core `agent-workflow` 2.0.0 self-test (713 unit tests and documentation consistency checks) on Linux and Windows;
- `agent-loop` unit tests for every module, and a **full-loop integration test that drives the real `wf` 2.0.0** (Memory Bank → orchestrated chain → review → second iteration through the change path → accept → Memory Bank update → close), including the guarantee that the agent-workflow tree is byte-identical before and after;
- a recorded example run (`agent-loop/examples/demo-project/`) revalidated with the real `wf validate --check-files` on every test run.

**Not verified** (alpha):

- use on real enterprise codebases, at scale, by real distributed teams;
- the quality of the language-model roles' judgement (tests use deterministic stand-ins for the agents);
- the change-certification branch of the loop end to end with `certify_change.py` (unit-tested with a faked status only);
- platforms and Python versions beyond the CI matrix; agent-workflow versions other than 2.0.0;
- identity: approvals record a name bound to exact content, but **do not authenticate the person** — rely on your repository's access controls.

Details: [docs/ALPHA_STATUS.md](./docs/ALPHA_STATUS.md).

## Repository layout

```text
e-agent-workflow/
  README.md                 this file
  docs/                     user guide, enterprise adoption guide, alpha status
  agent-workflow/           git submodule: the core method (arena-matteo/agent-workflow)
  agent-loop/               enterprise extensions: agents/, instructions/, skills/ (memory-bank, reflection-loop,
                            orchestrator, wfx), examples/demo-project/, its own docs
  .github/workflows/ci.yml  tests of both components on Linux and Windows
  .githooks/                commit-msg and pre-push hooks of this repository
  CONTRIBUTING.md  LICENSE
```

## License

[MIT](./LICENSE). Provided "as is", without warranty of any kind — see the alpha notice above.
