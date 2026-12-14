# Security Policy

> e-agent-workflow is **alpha** software ([docs/ALPHA_STATUS.md](docs/ALPHA_STATUS.md)): no independent security review has been performed and fixes are best effort.

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Report it privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability** (private vulnerability reporting). Only the maintainer sees the report.

Include, when you can:

- the commit of this repository (and of the `agent-workflow` submodule), your platform and Python version;
- the component (`agent-loop` / `wfx`, the core `wf`, an agent or skill file), the command or file involved and the exact steps to reproduce;
- the impact you expect (for example: a human gate that an agent can pass, an approval or decision that can be forged or replayed, a frozen context pack that can be altered without detection, a path that escapes the project, secret-looking text that is accepted);
- any proof of concept, with secrets and personal data removed.

Problems in the core method belong to [arena-matteo/agent-workflow](https://github.com/arena-matteo/agent-workflow/security); report them there, or here if you found them through this stack.

You will get an acknowledgement on a best-effort basis. Fixes go through the normal branch flow (`fix/` branch, pull request, promotion to `main`) and are noted in `agent-loop/CHANGELOG.md`; the advisory is published once a fix is available.

## Supported versions

| Version | Supported |
| --- | --- |
| latest `main` (alpha) | best effort |
| anything else | no |

## Scope and known limits

In scope: `wfx` and its libraries, the nine contracts, the agent, instruction and skill files as shipped, the CI and repository configuration.

Out of scope: the behaviour of the language models and AI tools that load the stack, and the security of the projects it is installed into. These are documented limits, not vulnerabilities: approvals and decisions record names but do not authenticate people; secret detection is heuristic; agent-workflow's guard hook does not know the `wfx` human-only commands.
