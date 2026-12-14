# Contributing to e-agent-workflow

This file describes how **this repository** is developed: setup, commits, branches, pull requests, the core submodule and releases. To *use* the stack, read [docs/USER_GUIDE.md](docs/USER_GUIDE.md).

> e-agent-workflow is **alpha** ([docs/ALPHA_STATUS.md](docs/ALPHA_STATUS.md)). Every change must keep that page accurate.

## Setup after cloning

```sh
git clone --recurse-submodules https://github.com/arena-matteo/e-agent-workflow.git
cd e-agent-workflow
git config core.hooksPath .githooks
git config --local user.name  "<your name>"
git config --local user.email "<id>+<user>@users.noreply.github.com"
python -m pip install -r agent-loop/requirements.txt
```

On GitHub, turn on **Settings → Emails → "Keep my email addresses private"** and **"Block command line pushes that expose my email"**.

Run the tests:

```sh
python agent-workflow/skills/agent-workflow/wf.py selftest
WF_PY=agent-workflow/skills/agent-workflow/wf.py python -m unittest discover -s agent-loop/skills/wfx/tests -p "test_*.py"
```

Without `WF_PY` (or the core next to `agent-loop/`) the integration tests **skip** themselves: make sure they ran.

## Public repository

The repository is public: anyone can read, clone, download and fork it. For now only the owner changes it:

- the owner is the only collaborator, so nobody else can push;
- interactions are limited to collaborators (renewed every six months): others cannot open issues or pull requests, or comment;
- workflows started by pull requests from forks wait for the owner's approval;
- secret scanning and push protection are on;
- commits, merges and pushes keep the owner's no-reply address, enforced by `.githooks/pre-push`.

Forks are welcome under the [MIT License](LICENSE).

## Repository structure

| Path | What | Changed how |
| --- | --- | --- |
| `agent-workflow/` | git submodule: the core method ([arena-matteo/agent-workflow](https://github.com/arena-matteo/agent-workflow)) | **never edited here**: changes go to the core repository; this repository only moves the pointer |
| `agent-loop/` | the enterprise extensions (Memory Bank, Reflection Loop, Orchestrator, `wfx`) | task branches in this repository |
| `docs/` | user guide, enterprise adoption guide, alpha status | task branches |
| `.github/`, `.githooks/` | CI, pull request template, git hooks | `chore/` branches |

`agent-loop/examples/demo-project/` is a recorded run whose digests cover raw bytes: never edit or re-save its files; regenerate it from the integration test when needed.

## Commit convention

The subject follows [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/). The `.githooks/commit-msg` hook enforces it:

```text
<type>[(scope)][!]: <imperative subject, at most 72 characters, no trailing period>
```

- Types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `build`, `ci`, `perf`.
- Scope: optional, lowercase (for example `wfx`, `mb`, `reflect`, `orch`, `contracts`, `agents`, `docs`, `core`, `repo`).
- Write the subject in the imperative: "add", not "added" or "adds". Count the length with every suffix included (for example ` [skip ci]`).
- One logical change per commit.
- `[skip ci]` only on intermediate commits: the last commit of a pull request must run CI. GitHub reads the marker in the body too, and a squash merge copies every commit message into its body, so write the squash message yourself.

## Identity and pushing

- Every commit must use a GitHub no-reply email (`*@users.noreply.github.com`), as author and as committer.
- The `.githooks/pre-push` hook refuses any push that contains another email.
- No force-push and no history rewrite on shared branches without explicit confirmation from the owner.
- Chain dependent git commands with `&&` (or `set -e`), never with `;`: a refused commit must stop the push.

## Branches

Two long-lived branches:

| Branch | Role | Receives |
| --- | --- | --- |
| `main` | **PROD**: what is released; the only branch that gets version tags (`v*`) | promotions from `env/dev` and hotfixes, by pull request only |
| `env/dev` | **SYST TEST**: finished tasks integrated and tested together; the default branch on GitHub | task branches, by pull request only |

```text
feat/<slug> ─┐
fix/<slug>  ─┼─(PR, squash)──► env/dev ──(PR "release: promote…", merge commit)──► main ──► tag vX.Y.Z
chore/<slug>─┘                    ▲                                                   │
                                  └──────────── fast-forward after promotion ─────────┘
```

- Work happens on short-lived branches cut from an up-to-date `env/dev`:
  - `feat/<task-slug>`: new features of the extensions or new documentation;
  - `fix/<task-slug>`: fixes;
  - `chore/<task-slug>`: tooling, CI, maintenance, submodule updates.
- **Task pull requests** target `env/dev` (the default) and are merged by **squash**, after green CI and the owner's approval. The pull request lists the task's acceptance criteria as a checklist, with evidence for each (see `.github/PULL_REQUEST_TEMPLATE.md`).
- Merge only at the exact commit that was checked: compare the pull request's head with the local commit and merge with that SHA (`gh api -X PUT repos/<owner>/e-agent-workflow/pulls/<n>/merge -f sha=<sha> -f merge_method=squash`).
- **Promotion to PROD**, when the owner decides: a pull request `env/dev` → `main` titled `release: promote env/dev to main (<date>)`, listing the tasks it brings, merged with a **merge commit** (`gh pr merge --merge`), never squash. Then fast-forward `env/dev` to `main`:

  ```sh
  git fetch origin && EAW_PROTECTED_PUSH=1 git push origin origin/main:refs/heads/env/dev
  ```

- **Hotfix**: `fix/<task-slug>` from `main`, pull request into `main` (`--base main`, squash), then a pull request `main` → `env/dev` merged with a merge commit.
- **No direct pushes** to `main` or `env/dev`. GitHub protects both (pull request required, no force push, no deletion; administrators are not enforced, for the fast-forward after a promotion), and `.githooks/pre-push` refuses any push that updates them, unless `EAW_PROTECTED_PUSH=1` is set for that one command; even then it refuses a push that is not a fast-forward.
- The repository bootstrap commits were the only direct commits to `main`.

## Updating the core submodule

The core is developed in its own repository with the same branching rules. To move this repository to a newer core:

```sh
git switch env/dev && git pull --ff-only
git switch -c chore/core-<version>
git -C agent-workflow fetch origin && git -C agent-workflow checkout <commit or tag on the core's main>
python agent-workflow/skills/agent-workflow/wf.py selftest
WF_PY=agent-workflow/skills/agent-workflow/wf.py python -m unittest discover -s agent-loop/skills/wfx/tests -p "test_*.py"
git add agent-workflow && git commit -m "chore(core): update agent-workflow to <version>"
```

Point only at commits that are on the core's `main` (released). Update `docs/ALPHA_STATUS.md` if the tested core version changes.

## Releasing a version

1. On a `chore/release-<version>` branch: update `agent-loop/VERSION`, `agent-loop/CHANGELOG.md`, the version references in `README.md` and `docs/`, and `docs/ALPHA_STATUS.md`.
2. Pull request into `env/dev`, squash merge.
3. Promote `env/dev` to `main` (above).
4. Tag the merge commit on `main`: `git tag -a v<version> -m "e-agent-workflow <version>" && git push origin v<version>`. Alpha releases use a pre-release suffix, for example `v1.0.0-alpha.1`.

## What every change must keep true

- Both test suites pass on the CI matrix (`.github/workflows/ci.yml`), with the integration tests actually running (not skipped).
- The extensions never modify, import or extend the core: they use only its public command line.
- `agent-loop/examples/demo-project/` stays byte-exact.
- Documentation links resolve; documented commands and options exist (the extension tests check their own docs).
- `docs/ALPHA_STATUS.md` describes what is and is not tested accurately.
