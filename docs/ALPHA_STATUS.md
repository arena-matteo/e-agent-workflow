# Alpha Status

**e-agent-workflow is alpha software.** This page states precisely what that means, so you can decide where it is safe to use.

## What "alpha" means here

- **Not production-proven.** The stack has not been used on real enterprise codebases, at scale, or by real distributed teams. Expect rough edges in the process as well as in the code.
- **Not thoroughly tested.** Automated tests exist and pass (below), but coverage of real-world situations — large repositories, many concurrent users, unusual tools and platforms, long-running loops — is limited.
- **Unstable interfaces.** Command names, options, JSON contracts and file layouts of the enterprise extensions (`agent-loop`) may change in incompatible ways before a 1.x stable release of this stack. The core (`agent-workflow` 2.0) is more mature, but it is also young.
- **No support commitment.** There is no SLA, no guaranteed fix time and no security response process beyond best effort.
- **No warranty.** The MIT License applies: the software is provided "as is".

Recommended use: **evaluation, pilots and non-critical projects**, with the repository controls described in [ENTERPRISE_ADOPTION.md](./ENTERPRISE_ADOPTION.md).

## What is tested

| Area | How | Where |
| --- | --- | --- |
| Core method (`agent-workflow` 2.0.0) | 713 unit tests and documentation/packaging consistency checks (`wf selftest`): validator, certifier, state/audit, scaffolding, install engine, hooks, legacy parity with 1.5.2 | CI of this repository and of the core repository, Linux and Windows |
| Extensions (`agent-loop` 1.0.0) | unit tests for every module of `wfx` | CI of this repository |
| Integration | one full-loop test that drives the **real** `wf` 2.0.0: Memory Bank → orchestrated chain → review → second iteration through the change path → accept → Memory Bank update → close | CI of this repository |
| Non-interference | the integration test checks that `wf status` / `wf next` are unchanged by the extensions' files, that the frozen pack resists live Memory Bank edits but not tampering, and that the core template tree is byte-identical before and after | CI of this repository |
| Example | the recorded run in `agent-loop/examples/demo-project/` is revalidated with the real `wf validate --check-files` and `wfx validate` on every run | CI of this repository |
| Install coexistence | `wf adopt`, `wf doctor`, `wf upgrade`, `wf uninstall`, `wf render-agents` probed with the extensions installed alongside | manual, documented in `agent-loop/INTEGRATION_GUIDE.md` |

The CI matrix of this repository is listed in `.github/workflows/ci.yml`.

## What is not tested

- **Agent judgement.** The tests check the contracts around the agents (files, schemas, digests, gates). The language-model roles are played by deterministic stand-ins; the quality of real agents' plans, code and reviews depends on the model and the AI tool you use.
- **Change certification end to end in the loop.** The `certify` / reservations branch of the orchestrator is unit-tested with a faked `wf status`, not end to end with the core's `certify_change.py`.
- **Other versions.** Only agent-workflow 2.0.0 is tested; `wfx doctor` refuses other major versions.
- **Other harnesses.** Agent files target the local harness; Copilot rendering exists; other tools (for example `.claude/` layouts) need manual adaptation and are untested.
- **Scale and concurrency.** No load tests: large Memory Banks, many tasks, many simultaneous users.
- **Identity.** Approvals record names; nothing authenticates people.
- **Security review.** No independent security audit has been performed.

## Known limits (by design, for now)

- `wfx render-agents` supports the Copilot harness only.
- `wf render-agents --harness copilot` blocks when the extensions' agents are in the same folder (render them separately).
- agent-workflow's guard hook does not know the `wfx` human-only commands; add your own hook.
- Secret detection is heuristic.

## Before using it on a real project

1. Pin a commit of this repository (and therefore of the core submodule).
2. Run both test suites on your platform (see the [user guide](./USER_GUIDE.md#4-installation)).
3. Apply the repository controls (protected branches, CODEOWNERS, CI validation).
4. Start with small, low-risk tasks and walk through the audit trail of a few of them with the people who will rely on it.

## Reporting problems

Security problems: report them privately as described in [SECURITY.md](../SECURITY.md).

For everything else: the repository currently accepts interactions from collaborators only. If you use a fork, record problems there with: the commit of this repository, the platform and Python version, the exact command, its output, and (when possible) the task folder involved with secrets removed.
