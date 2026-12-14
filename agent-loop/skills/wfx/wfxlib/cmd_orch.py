"""``wfx orch ...``: the Orchestrator commands."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from wfxlib import mb, orch
from wfxlib.cli import add_common, context, emit
from wfxlib.common import EXIT_OK, WfxError, load_json, rel_posix, require_slug


def _request_text(args: argparse.Namespace, root: Path) -> str:
    if args.request and args.request_file:
        raise WfxError("give either --request or --request-file")
    if args.request_file:
        path = Path(args.request_file) if Path(args.request_file).is_absolute() else root / args.request_file
        return path.read_text(encoding="utf-8-sig")
    if not args.request:
        raise WfxError("--request (or --request-file) is required")
    return args.request


def run_init(args: argparse.Namespace) -> int:
    root, wf = context(args)
    slug = require_slug(args.slug)
    text = _request_text(args, root)
    event = orch.open_loop(root, slug, text, args.actor)
    lines = ["Opened the loop of %s (event %04d)." % (slug, event["seq"])]
    if not args.no_pack and (root / args.kb_dir).is_dir():
        result = mb.build_pack(root, slug, kb_dir=args.kb_dir, query=args.query or text, tags=args.tag or [], paths=args.path or [])
        lines.append("Froze the Memory Bank context: %s (%d fact(s))." % (result["files"][0], len(result["pack"]["envelope"]["facts"])))
        lines += ["  warning: %s" % item for item in result["pack"]["warnings"]]
    elif not (root / args.kb_dir).is_dir():
        lines.append("No Memory Bank at %s: continuing without a context pack." % args.kb_dir)
    lines.append("Next: `wfx orch next %s`" % slug)
    return emit(args, {"event": event}, "\n".join(lines))


def run_optimize(args: argparse.Namespace) -> int:
    root, _ = context(args)
    slug = require_slug(args.slug)
    optimized: Dict[str, Any] = {}
    author = args.author
    if args.packet:
        path = Path(args.packet) if Path(args.packet).is_absolute() else root / args.packet
        loaded = load_json(path)
        optimized = dict(loaded["optimized"] if isinstance(loaded, dict) and "optimized" in loaded else loaded)
        author = author or "Orchestrator"
    if args.objective:
        optimized["objective"] = args.objective
    if args.task_class:
        optimized["task_class_hint"] = args.task_class
    scope = dict(optimized.get("scope") or {})
    for flag, key in ((args.allow, "allowed_paths"), (args.exclude, "exclusions"), (args.constraint, "constraints")):
        if flag:
            scope[key] = list(scope.get(key, [])) + list(flag)
    if scope:
        optimized["scope"] = scope
    hints: List[Dict[str, Any]] = list(optimized.get("acceptance_hints", []))
    hints += [orch.parse_accept(item) for item in args.accept or []]
    hints += [orch.parse_accept(item, observation=True) for item in args.accept_observation or []]
    if hints:
        optimized["acceptance_hints"] = hints
    for flag, key in ((args.non_goal, "non_goals"), (args.assumption, "assumptions"), (args.question, "blocking_questions")):
        if flag:
            optimized[key] = list(optimized.get(key, [])) + list(flag)
    number, files, packet = orch.build_request(root, slug, optimized=optimized, author=author or "human", kb_dir=args.kb_dir, from_seed=args.from_seed, force=args.force)
    lines = ["Created %s (+ .json); quality %s." % (rel_posix(files[0], root), "passed" if packet["quality"]["passed"] else "FAILED (forced)")]
    lines += ["  %s %s: %s" % ("ok  " if item["passed"] else "FAIL", item["id"], item["detail"]) for item in packet["quality"]["checks"]]
    lines += ["", "Paste-ready prompt for the Promptizer:", "", packet["promptizer_prompt"]]
    return emit(args, {"revision": number, "files": [rel_posix(path, root) for path in files], "quality": packet["quality"]}, "\n".join(lines))


def run_status(args: argparse.Namespace) -> int:
    root, wf = context(args)
    state = orch.derive_state(root, require_slug(args.slug), wf, args.kb_dir)
    if args.json:
        return emit(args, state)
    print("Task %s - iteration %d - phase %s%s" % (args.slug, state["iteration"], state["phase"], " (%s)" % state["stage"] if state["stage"] else ""))
    for key, value in state["artifacts"].items():
        if value:
            print("  %-8s %s" % (key, value if isinstance(value, str) else ", ".join(value)))
    if state["gate"]:
        print("  gate     %s - %s" % (state["gate"]["recommendation"], "; ".join(state["gate"]["reasons"])))
    for item in state["warnings"]:
        print("  warning  %s" % item)
    return EXIT_OK


def run_next(args: argparse.Namespace) -> int:
    root, wf = context(args)
    action = orch.next_action(root, require_slug(args.slug), wf, args.kb_dir)
    if args.json:
        return emit(args, action)
    print("Phase %s%s (iteration %d) - next: %s" % (action["phase"], " / %s" % action["stage"] if action["stage"] else "", action["iteration"], action["worker"]))
    print(action["summary"])
    for item in action["warnings"]:
        print("warning: %s" % item)
    if action["prompt"]:
        print("\n--- paste to %s ---\n%s\n--- end ---" % (action["worker"], action["prompt"]))
    if action["commands"]:
        print("\nCommands:")
        for command in action["commands"]:
            print("  %s" % command)
    if action["artifacts"]:
        print("\nArtifacts: %s" % ", ".join(item for item in action["artifacts"] if item))
    return EXIT_OK


def run_decide(args: argparse.Namespace) -> int:
    root, wf = context(args)
    event = orch.decide(root, require_slug(args.slug), wf, args.outcome, args.reason, accept_reservations=args.accept_reservations, override=args.override, actor=args.actor, kb_dir=args.kb_dir)
    return emit(args, event, "Recorded decision %04d: %s (iteration %d). Next: `wfx orch next %s`" % (event["seq"], args.outcome, event["data"]["iteration"], args.slug))


def run_iterate(args: argparse.Namespace) -> int:
    root, wf = context(args)
    event = orch.start_iteration(root, require_slug(args.slug), wf, args.actor, args.kb_dir)
    return emit(args, event, "Started iteration %d. Next: `wfx orch next %s` (refresh the Memory Bank pack, then optimize from the seed)." % (event["data"]["iteration"], args.slug))


def run_accept_reservations(args: argparse.Namespace) -> int:
    root, _ = context(args)
    event = orch.accept_reservations(root, require_slug(args.slug), args.reason, args.actor)
    return emit(args, event, "Recorded the acceptance of the reservations (event %04d)." % event["seq"])


def run_kb_update(args: argparse.Namespace) -> int:
    root, _ = context(args)
    event = orch.record_kb_update(root, require_slug(args.slug), args.outcome, args.reason, args.actor)
    return emit(args, event, "Recorded the Memory Bank update outcome (event %04d)." % event["seq"])


def run_close(args: argparse.Namespace) -> int:
    root, wf = context(args)
    event = orch.close_loop(root, require_slug(args.slug), wf, args.outcome, args.reason, args.actor, args.kb_dir, args.skip_memory)
    return emit(args, event, "Closed the loop of %s (%s)." % (args.slug, args.outcome))


def _actor(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--actor", help="who records this (default: WFX_APPROVER, WF_APPROVER or the OS user)")


def register(subparsers: "argparse._SubParsersAction") -> None:
    top = subparsers.add_parser("orch", help="Orchestrator: init, optimize, status, next, decide, iterate, close")
    sub = top.add_subparsers(dest="orch_command", metavar="<orch command>")
    sub.required = True

    init = sub.add_parser("init", help="open the loop with the raw request (and freeze the Memory Bank context)")
    init.add_argument("slug")
    init.add_argument("--request", help="the raw request text")
    init.add_argument("--request-file", help="file with the raw request")
    init.add_argument("--query", help="Memory Bank query (default: the request)")
    init.add_argument("--tag", action="append")
    init.add_argument("--path", action="append")
    init.add_argument("--no-pack", action="store_true", help="do not build the context pack now")
    _actor(init)
    add_common(init, json_flag=True, kb=True, wf=True)
    init.set_defaults(func=run_init)

    optimize = sub.add_parser("optimize", help="prompt optimizer: build the optimized request packet for the Promptizer")
    optimize.add_argument("slug")
    optimize.add_argument("--objective", help="one sentence stating the single outcome")
    optimize.add_argument("--task-class", choices=["question", "small_change", "substantial", "unspecified"])
    optimize.add_argument("--allow", action="append", metavar="PATH", help="allowed path (repeatable)")
    optimize.add_argument("--exclude", action="append", metavar="TEXT", help="exclusion (repeatable)")
    optimize.add_argument("--constraint", action="append", metavar="TEXT", help="constraint (repeatable)")
    optimize.add_argument("--accept", action="append", metavar="'COMMAND => EXPECTED'", help="acceptance hint with a runnable check (repeatable)")
    optimize.add_argument("--accept-observation", action="append", metavar="'CONDITION => RESULT'", help="acceptance hint without a command (repeatable)")
    optimize.add_argument("--non-goal", action="append")
    optimize.add_argument("--assumption", action="append")
    optimize.add_argument("--question", action="append", help="the one blocking question, if any")
    optimize.add_argument("--from-seed", metavar="PATH", help="change seed of the Optimizer (iteration 2 and later)")
    optimize.add_argument("--packet", metavar="FILE", help="JSON written by the Orchestrator agent (an `optimized` object)")
    optimize.add_argument("--author")
    optimize.add_argument("--force", action="store_true", help="write the packet even if quality checks fail")
    add_common(optimize, json_flag=True, kb=True)
    optimize.set_defaults(func=run_optimize)

    status = sub.add_parser("status", help="where the loop stands (derived from the artifacts)")
    status.add_argument("slug")
    add_common(status, json_flag=True, kb=True, wf=True)
    status.set_defaults(func=run_status)

    nxt = sub.add_parser("next", help="who acts next, with the exact text and commands")
    nxt.add_argument("slug")
    add_common(nxt, json_flag=True, kb=True, wf=True)
    nxt.set_defaults(func=run_next)

    decide = sub.add_parser("decide", help="HUMAN: record the outcome of the evaluation gate")
    decide.add_argument("slug")
    decide.add_argument("outcome", choices=list(orch.OUTCOMES))
    decide.add_argument("--reason", required=True)
    decide.add_argument("--accept-reservations", action="store_true", help="explicitly accept the reservations of the review")
    decide.add_argument("--override", action="store_true", help="decide against the gate recommendation (recorded)")
    _actor(decide)
    add_common(decide, json_flag=True, kb=True, wf=True)
    decide.set_defaults(func=run_decide)

    iterate = sub.add_parser("iterate", help="start the next iteration from the change seed")
    iterate.add_argument("slug")
    _actor(iterate)
    add_common(iterate, json_flag=True, kb=True, wf=True)
    iterate.set_defaults(func=run_iterate)

    reservations = sub.add_parser("accept-reservations", help="HUMAN: accept the reservations of a change certificate")
    reservations.add_argument("slug")
    reservations.add_argument("--reason", required=True)
    _actor(reservations)
    add_common(reservations, json_flag=True)
    reservations.set_defaults(func=run_accept_reservations)

    kb_update = sub.add_parser("kb-update", help="record that the Memory Bank update was applied, rejected or deferred")
    kb_update.add_argument("slug")
    kb_update.add_argument("outcome", choices=["applied", "rejected", "deferred"])
    kb_update.add_argument("--reason", default="recorded")
    _actor(kb_update)
    add_common(kb_update, json_flag=True)
    kb_update.set_defaults(func=run_kb_update)

    close = sub.add_parser("close", help="HUMAN: close the loop")
    close.add_argument("slug")
    close.add_argument("--outcome", required=True, choices=["accepted", "stopped", "escalated"])
    close.add_argument("--reason", required=True)
    close.add_argument("--skip-memory", action="store_true", help="close as accepted without the Memory Bank update (recorded as deferred)")
    _actor(close)
    add_common(close, json_flag=True, kb=True, wf=True)
    close.set_defaults(func=run_close)
