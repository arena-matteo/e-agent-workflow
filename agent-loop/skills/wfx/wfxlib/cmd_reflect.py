"""``wfx reflect ...``: the Evaluator-Optimizer commands."""
from __future__ import annotations

import argparse
from typing import List

from wfxlib import reflect
from wfxlib.cli import add_common, context, emit
from wfxlib.common import EXIT_FAIL, EXIT_OK, rel_posix, require_slug


def run_dossier(args: argparse.Namespace) -> int:
    root, wf = context(args)
    number, files, document = reflect.build_dossier(root, require_slug(args.slug), wf)
    signals = document["signals"]
    lines = ["Created %s (+ .md): %d criteria, %d delivered file(s), %d signal(s), integrity %s." % (
        rel_posix(files[0], root), len(document["criteria"]), len(document["delivered"]), len(signals),
        "ok" if document["integrity"]["all_ok"] else document["integrity"]["reason"] or "unchecked")]
    lines += ["  signal %s %s (%s): %s" % (item["id"], item["kind"], item["severity_hint"], item["text"]) for item in signals]
    lines.append("The Evaluator reads the Markdown twin, then writes WORKFLOW_HANDOFFS/%s/reflection/review.r<N>.json." % args.slug)
    return emit(args, {"revision": number, "files": [rel_posix(path, root) for path in files], "signals": signals}, "\n".join(lines))


def run_gate(args: argparse.Namespace) -> int:
    root, wf = context(args)
    result = reflect.gate(root, require_slug(args.slug), wf, args.max_iterations)
    if args.json:
        emit(args, result)
    else:
        print("Gate for %s: %s" % (args.slug, result["recommendation"]))
        for reason in result["reasons"]:
            print("  - %s" % reason)
        if result["iteration"]:
            print("  iteration %d of %d, verdict %s, open %s%s" % (
                result["iteration"], result["max_iterations"], result["verdict"],
                ", ".join("%d %s" % (count, name) for name, count in result["counts"].items() if count) or "nothing",
                "; resolved since the last iteration: %d" % result["resolved"] if result["resolved"] else ""))
        print("The gate only recommends: a human records the decision with `wfx orch decide`.")
    return EXIT_OK if result["recommendation"] in ("ACCEPT", "ACCEPT_WITH_RESERVATIONS") else EXIT_FAIL


def run_seed(args: argparse.Namespace) -> int:
    root, wf = context(args)
    number, files, document = reflect.make_seed(root, require_slug(args.slug), wf, include_minor=args.include_minor)
    lines = [
        "Created %s (+ .md): change kind %s, %d change criteria, %d regression candidate(s), %d test seed(s)." % (
            rel_posix(files[0], root), document["change"]["kind"], len(document["candidate_criteria"]["change"]),
            len(document["candidate_criteria"]["regression"]), len(document["test_seeds"])),
        "Give the Promptizer the paste-ready text of the .md (or run `wfx orch optimize %s --from-seed %s`)." % (args.slug, rel_posix(files[0], root)),
    ]
    lines += ["  deferred: %s" % item for item in document["deferred"]]
    return emit(args, {"revision": number, "files": [rel_posix(path, root) for path in files]}, "\n".join(lines))


def run_learn(args: argparse.Namespace) -> int:
    root, _ = context(args)
    result = reflect.make_learning_proposal(root, require_slug(args.slug), args.kb_dir, author=args.author)
    lines = ["Created %s with %d operation(s). A human reviews it: wfx mb approve %s --statement \"...\"" % (result["path"], result["ops"], result["path"])]
    lines += ["  note: %s" % item for item in result["notes"]]
    return emit(args, result, "\n".join(lines))


def register(subparsers: "argparse._SubParsersAction") -> None:
    top = subparsers.add_parser("reflect", help="Evaluator-Optimizer: dossier, gate, seed, learn")
    sub = top.add_subparsers(dest="reflect_command", metavar="<reflect command>")
    sub.required = True

    dossier = sub.add_parser("dossier", help="build the review dossier of a delivered task")
    dossier.add_argument("slug")
    add_common(dossier, json_flag=True, wf=True)
    dossier.set_defaults(func=run_dossier)

    gate = sub.add_parser("gate", help="recommend what to do after the reviews (exit 0 only for ACCEPT*)")
    gate.add_argument("slug")
    gate.add_argument("--max-iterations", type=int, default=reflect.DEFAULT_MAX_ITERATIONS, help="iterations before escalating (default %(default)s)")
    add_common(gate, json_flag=True, wf=True)
    gate.set_defaults(func=run_gate)

    seed = sub.add_parser("seed", help="turn open findings into the input of an agent-workflow change brief")
    seed.add_argument("slug")
    seed.add_argument("--include-minor", action="store_true", help="also seed open minor findings")
    add_common(seed, json_flag=True, wf=True)
    seed.set_defaults(func=run_seed)

    learn = sub.add_parser("learn", help="create a Memory Bank proposal from the learnings of the reviews")
    learn.add_argument("slug")
    learn.add_argument("--author", default="Optimizer")
    add_common(learn, json_flag=True, kb=True)
    learn.set_defaults(func=run_learn)
