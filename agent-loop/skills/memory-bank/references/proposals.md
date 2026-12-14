# Proposals reference — changing the Memory Bank

Nothing writes the Memory Bank directly while a workflow task runs. A **proposal** lists small structural operations; a human approves exactly that content; only then can it be applied. The shape deliberately mirrors agent-workflow's plan approval (`wf approve`): create-only files, a content digest, a human-only approval step.

## Lifecycle

| Step | Command | Who | Writes |
| --- | --- | --- | --- |
| Propose | `wfx mb propose <slug> --ops ops.json --rationale "…" [--origin review=<path>] [--evidence <path>]` or `wfx reflect learn <slug>` | Memory Keeper / Optimizer | `WORKFLOW_HANDOFFS/<slug>/context/proposals/kb-proposal.p<N>.json` (status `pending`) |
| Review | read the operations in the proposal file; `wfx mb approve` prints every operation in full (long ones are cut with a pointer to the file) before it asks for the confirmation | Human | — |
| Approve | `wfx mb approve <proposal>` (interactive: type the first 8 characters of the digest and the statement; scripted: `--confirm DIGEST8 --statement "…"`) | **Human only** | `kb-proposal.p<N>.approved.json` with approver, time, statement, `approved_sha256` |
| Dry run | `wfx mb apply <proposal>` | Memory Keeper | nothing (prints the diff) |
| Apply | `wfx mb apply <proposal> --apply [--rebase]` | Memory Keeper (after approval) | the entries, `.history/<proposal>/<file>` backups, regenerated index, `kb-applied.p<N>.json` |

`wfx orch next <slug>` shows which of these is due.

## Operations (`ops.json`)

A JSON list, or an object with an `ops` list (see `templates/proposal-ops.example.json`). `file` is relative to the Memory Bank folder and must be an entry (`.md`, not `00-index.md`, not inside `proposals/` or a folder starting with `.`).

| `op` | Fields | Effect |
| --- | --- | --- |
| `append_section` | `file`, `heading`, `text` | Adds `text` at the end of the direct body of the heading (before any subsection) |
| `replace_section` | `file`, `heading`, `text` | Replaces the direct body of the heading; subsections are kept |
| `add_file` | `file`, `content` | Creates a new entry (needs front matter; never overwrites; `id` must be new) |
| `set_field` | `file`, `field`, `value` | Sets a front-matter field (for example a decision `status`) |

`heading` is the heading text (case-insensitive); `Parent > Child` disambiguates. A heading that is missing or ambiguous refuses the proposal at `propose` time. Touched entries get `updated` set to today unless the proposal sets it.

## Safety checks (at propose and again at apply)

- Every operation targets a path inside the Memory Bank; secrets in the result are refused; a new fact id may not exist anywhere in the Memory Bank (`[CONV-3]` cannot be added twice).
- **Optimistic concurrency.** `propose` records `expect_sha256` (digest of the file it was written against, line endings ignored). If the file changed meanwhile, `apply` stops and says so: write a new proposal, or apply with `--rebase` after checking that the headings still make sense. This is how two people proposing against different versions are told apart.
- **Content-bound approval.** `apply` recomputes the digest of the approved snapshot and, when the draft is next to it, of the draft: any edit after approval is rejected.
- **Atomic.** Backups first, then writes, then lint; a new lint error rolls everything back. Pre-existing errors do not block.
- **Idempotent.** A proposal with a `kb-applied` record is never applied twice.
- CRLF files stay CRLF.

## Learnings from a review → operations

`wfx reflect learn <slug>` maps the `kb_learnings` of the reviews of the latest dossier:

| Learning `type` | Operation |
| --- | --- |
| `lesson` | `conventions.md` → `Lessons learned`, new `[CONV-n]` fact |
| `convention` | `conventions.md` → `Conventions`, new `[CONV-n]` fact |
| `constraint` | `safety.md` → `Constraints`, new `[SAFE-n]` fact |
| `progress` | `progress.md` → `Done` |
| `issue` | `progress.md` → `Known issues` |
| `context` | `active-context.md` → `Recent changes` |
| `decision` | new `decisions/ADR-<n>-<slug>.md` from `templates/adr.template.md`, status `proposed` (a human completes and accepts it later) |

## Several projects and several people

- Decisions that bind several projects live in a shared Memory Bank folder; each project reads it with `--extra-kb`. A decision is changed with a proposal against the **shared** folder (`--kb-dir <shared>`), approved by the people who own it.
- Proposals, approvals and records are separate create-only files: two people working at the same time never overwrite each other. If both take the same revision number the second one is renumbered (`p1`, `p2`). What the tools cannot do is make two *meanings* agree: the `expect_sha256` check and the human approval are the protection.
- The approval records a name and a statement; it does not authenticate the person. Use `--source-ref` to point at the ticket or message where the approval happened.
