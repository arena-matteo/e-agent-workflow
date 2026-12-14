"""``wfx mb ...``: the Memory Bank commands."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from wfxlib import mb, mb_ops
from wfxlib.cli import add_common, context, emit
from wfxlib.common import EXIT_FAIL, EXIT_OK, WfxError, clean_rel, load_json, rel_posix, require_slug


def run_init(args: argparse.Namespace) -> int:
    root, _ = context(args)
    result = mb.init_kb(root, args.kb_dir, args.project_name)
    text = "Memory Bank %s: created %d file(s), kept %d existing.\nFill every <FILL...> placeholder, then run `wfx mb lint` and `wfx mb index --apply`." % (
        args.kb_dir, len(result["created"]), len(result["skipped"]))
    return emit(args, result, text)


def run_lint(args: argparse.Namespace) -> int:
    root, _ = context(args)
    kbs = mb.load_all(root, args.kb_dir, mb.parse_extra_specs(args.extra_kb))
    errors: List[str] = []
    warnings: List[str] = []
    for kb in kbs:
        found_errors, found_warnings = mb.lint_kb(kb, stale_days=args.stale_days)
        errors += found_errors
        warnings += found_warnings
    if args.strict:
        errors, warnings = errors + warnings, []
    payload = {"entries": sum(len(kb.entries) for kb in kbs), "errors": errors, "warnings": warnings}
    if args.json:
        emit(args, payload)
    else:
        print("Memory Bank lint: %d entr%s, %d error(s), %d warning(s)" % (payload["entries"], "y" if payload["entries"] == 1 else "ies", len(errors), len(warnings)))
        for item in errors:
            print("  ERROR   %s" % item)
        for item in warnings:
            print("  warning %s" % item)
    return EXIT_FAIL if errors else EXIT_OK


def run_index(args: argparse.Namespace) -> int:
    root, _ = context(args)
    result = mb.write_index(mb.load_kb(root, args.kb_dir), apply=args.apply)
    text = "index digest %s over %d entr%s; %s: %s" % (
        result["digest"][:12], result["entries"], "y" if result["entries"] == 1 else "ies",
        "wrote" if args.apply else "would change (dry run, add --apply)", ", ".join(result["changed"]) or "nothing, already current")
    return emit(args, result, text)


def run_pack(args: argparse.Namespace) -> int:
    root, _ = context(args)
    require_slug(args.slug)
    result = mb.build_pack(
        root, args.slug, kb_dir=args.kb_dir, query=args.query or "", tags=args.tag or [], paths=args.path or [],
        include=args.include or [], extra_specs=args.extra_kb or [], lean=args.lean, budget=args.budget, max_facts=args.max_facts)
    pack = result["pack"]
    lines = [
        "Created %s (+ .json): %d source(s), %d fact(s), %d of %d characters." % (
            result["files"][0], len(pack["sources"]), len(pack["envelope"]["facts"]), pack["selection"]["used_chars"], pack["selection"]["budget_chars"]),
        "Index it in the brief as artifact KB-PACK (sha256 %s); the ready-to-paste fragments are under `envelope` in %s." % (pack["pack"]["sha256"][:12], result["files"][1]),
    ]
    lines += ["  warning: %s" % item for item in pack["warnings"]]
    return emit(args, result, "\n".join(lines))


def run_drift(args: argparse.Namespace) -> int:
    root, _ = context(args)
    result = mb.drift(root, require_slug(args.slug))
    if args.json:
        emit(args, result)
    elif result["status"] == "none":
        print("No pack for %s yet." % args.slug)
    else:
        print("%s: %s" % (result["pack"], result["status"]))
        for label in ("changed", "missing", "added"):
            if result[label]:
                print("  %s: %s" % (label, ", ".join(result[label])))
        if result["status"] == "stale":
            print("Ask for a new pack revision (`wfx mb pack %s ...`) before the next stage relies on the old one." % args.slug)
    return EXIT_FAIL if result["status"] == "stale" else EXIT_OK


def run_context(args: argparse.Namespace) -> int:
    root, _ = context(args)
    result = mb.update_context(root, args.kb_dir, args.file, args.apply)
    if args.json:
        return emit(args, result)
    if not result["changed"]:
        print("%s is already current." % result["file"])
    else:
        print(result["diff"] or "(new file)")
        print("%s %s" % ("Wrote" if result["applied"] else "Dry run: would %s" % ("create" if result["created"] else "update"), result["file"]) + ("" if result["applied"] else " (add --apply; only the Memory Bank block is touched)"))
    return EXIT_OK


def run_propose(args: argparse.Namespace) -> int:
    root, _ = context(args)
    document = load_json(Path(args.ops) if Path(args.ops).is_absolute() else root / args.ops)
    ops: List[Dict[str, Any]] = document["ops"] if isinstance(document, dict) and "ops" in document else document
    if not isinstance(ops, list) or not ops:
        raise WfxError("--ops must hold a non-empty list of operations (or an object with an 'ops' list)")
    origin = None
    if args.origin:
        kind, _, path = args.origin.partition("=")
        if kind not in ("review", "report", "manual") or not path:
            raise WfxError("--origin expects review=PATH, report=PATH or manual=PATH")
        origin = (kind, path)
    number, path, proposal = mb_ops.propose(
        root, require_slug(args.slug), ops, rationale=args.rationale, author=args.author, kb_dir=args.kb_dir, origin=origin, evidence=args.evidence or [])
    text = "Created %s (%d operation(s), digest %s).\nA human reviews it and runs: wfx mb approve %s --statement \"...\"" % (
        rel_posix(path, root), len(proposal["ops"]), mb_ops.proposal_digest(proposal)[:12], rel_posix(path, root))
    return emit(args, {"path": rel_posix(path, root), "revision": number}, text)


def run_approve(args: argparse.Namespace) -> int:
    root, _ = context(args)
    path = Path(args.proposal) if Path(args.proposal).is_absolute() else root / args.proposal
    target = mb_ops.approve(path, approver=args.approver, statement=args.statement, confirm=args.confirm, source_ref=args.source_ref)
    print("Wrote %s" % rel_posix(target, root))
    return EXIT_OK


def run_apply(args: argparse.Namespace) -> int:
    root, _ = context(args)
    path = Path(args.proposal) if Path(args.proposal).is_absolute() else root / args.proposal
    result = mb_ops.apply_proposal(root, path, kb_dir=args.kb_dir, apply=args.apply, rebase=args.rebase)
    if args.json:
        return emit(args, result)
    print(result["diff"] or "(no change)")
    if result["applied"]:
        print("Applied %s: %s. Record: %s" % (result["proposal"], ", ".join(result["files"]), result["record"]))
    else:
        print("Dry run for %s: %s. Add --apply to write it." % (result["proposal"], ", ".join(result["files"]) or "no file changes"))
    return EXIT_OK


def register(subparsers: "argparse._SubParsersAction") -> None:
    top = subparsers.add_parser("mb", help="Memory Bank: init, lint, index, pack, drift, context, propose, approve, apply")
    sub = top.add_subparsers(dest="mb_command", metavar="<mb command>")
    sub.required = True

    init = sub.add_parser("init", help="create the template entries (never overwrites)")
    init.add_argument("--project-name", default="this project")
    add_common(init, json_flag=True, kb=True)
    init.set_defaults(func=run_init)

    lint = sub.add_parser("lint", help="check the entries (front matter, ids, facts, size, secrets, index freshness)")
    lint.add_argument("--strict", action="store_true", help="treat warnings as errors")
    lint.add_argument("--stale-days", type=int, default=30, help="age after which a volatile entry is reported (default %(default)s)")
    lint.add_argument("--extra-kb", action="append", metavar="[ALIAS=]PATH", help="also lint another Memory Bank (repeatable)")
    add_common(lint, json_flag=True, kb=True)
    lint.set_defaults(func=run_lint)

    index = sub.add_parser("index", help="regenerate index.json and 00-index.md (dry run unless --apply)")
    index.add_argument("--apply", action="store_true", help="write the files")
    add_common(index, json_flag=True, kb=True)
    index.set_defaults(func=run_index)

    pack = sub.add_parser("pack", help="freeze the relevant Memory Bank context for a task under WORKFLOW_HANDOFFS/<slug>/context/")
    pack.add_argument("slug")
    pack.add_argument("--query", help="free text of the request (keywords select topic entries)")
    pack.add_argument("--tag", action="append", help="select entries with this tag (repeatable)")
    pack.add_argument("--path", action="append", help="select entries that describe this project path (repeatable)")
    pack.add_argument("--include", action="append", metavar="ID", help="force an entry in (repeatable)")
    pack.add_argument("--extra-kb", action="append", metavar="[ALIAS=]PATH", help="read another Memory Bank too, e.g. a portfolio of decisions (repeatable)")
    pack.add_argument("--lean", action="store_true", help="only safety, verification and matching entries (skip core and volatile)")
    pack.add_argument("--budget", type=int, default=12000, help="character budget of the pack (default %(default)s)")
    pack.add_argument("--max-facts", type=int, default=40, help="cap of the facts list (default %(default)s)")
    add_common(pack, json_flag=True, kb=True)
    pack.set_defaults(func=run_pack)

    drift = sub.add_parser("drift", help="compare the latest pack of a task with the live Memory Bank (exit 1 when stale)")
    drift.add_argument("slug")
    add_common(drift, json_flag=True)
    drift.set_defaults(func=run_drift)

    ctx = sub.add_parser("context", help="render the Memory Bank block of project-context.md (dry run unless --apply)")
    ctx.add_argument("--file", help="context file (default project-context.md or .github/project-context.md)")
    ctx.add_argument("--apply", action="store_true", help="write the file (a human runs this)")
    add_common(ctx, json_flag=True, kb=True)
    ctx.set_defaults(func=run_context)

    propose = sub.add_parser("propose", help="write a create-only proposal to change the Memory Bank")
    propose.add_argument("slug")
    propose.add_argument("--ops", required=True, help="JSON file with the operations")
    propose.add_argument("--rationale", required=True)
    propose.add_argument("--author", default="Memory Keeper")
    propose.add_argument("--origin", metavar="review|report|manual=PATH")
    propose.add_argument("--evidence", action="append", metavar="PATH", help="evidence file (repeatable)")
    add_common(propose, json_flag=True, kb=True)
    propose.set_defaults(func=run_propose)

    approve = sub.add_parser("approve", help="HUMAN ONLY: approve exactly this proposal (writes the approved snapshot)")
    approve.add_argument("proposal")
    approve.add_argument("--approver")
    approve.add_argument("--statement", help="the approver's own statement")
    approve.add_argument("--source-ref", help="resolvable reference of the approval event")
    approve.add_argument("--confirm", metavar="DIGEST8", help="first 8 characters of the digest shown in the review")
    add_common(approve)
    approve.set_defaults(func=run_approve)

    apply = sub.add_parser("apply", help="apply an approved proposal (dry run unless --apply)")
    apply.add_argument("proposal")
    apply.add_argument("--apply", action="store_true", help="write the changes")
    apply.add_argument("--rebase", action="store_true", help="accept that a file changed since the proposal was written")
    add_common(apply, json_flag=True, kb=True)
    apply.set_defaults(func=run_apply)
