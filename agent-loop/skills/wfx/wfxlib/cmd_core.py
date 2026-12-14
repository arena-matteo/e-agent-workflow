"""``wfx doctor`` and ``wfx validate``: environment check and contract validation of any wfx sidecar."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from wfxlib import __version__, contracts, mb, mb_ops, reflect, render, wfbridge
from wfxlib.cli import add_common, context
from wfxlib.common import EXIT_FAIL, EXIT_OK, WfxError, load_object, sha256_file
from wfxlib.contracts import KINDS, schema_errors

SKILL_FOLDERS = ("skills", ".github/skills", ".claude/skills")
AGENT_FOLDERS = ("agents", ".github/agents", ".claude/agents")


def check_artifacts(root: Path, items: List[Dict[str, Any]], label: str) -> List[str]:
    errors: List[str] = []
    for item in items:
        path = root / item["path"]
        if not path.is_file():
            errors.append("%s: missing artifact %s" % (label, item["path"]))
        elif sha256_file(path) != item["sha256"]:
            errors.append("%s: stale artifact %s (sha256 differs)" % (label, item["path"]))
    return errors


def semantic(root: Path, path: Path, document: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    kind = document.get("kind")
    errors: List[str] = []
    warnings: List[str] = []
    if kind == "review":
        return reflect.validate_review(root, document)
    if kind == "kb-pack":
        target = root / document["pack"]["path"]
        if not target.is_file() or sha256_file(target) != document["pack"]["sha256"]:
            errors.append("the pack file %s is missing or changed after the pack was written" % document["pack"]["path"])
        errors += check_artifacts(root, document["envelope"]["artifacts"], "envelope")
    elif kind in ("change-seed", "request-packet"):
        errors += check_artifacts(root, document["envelope"]["artifacts"], "envelope")
        if kind == "request-packet" and not document["quality"]["passed"]:
            warnings.append("the quality checks of this packet did not all pass")
    elif kind == "kb-proposal":
        if document["approval"]["status"] == "approved":
            try:
                mb_ops.verify_approved(path)
            except WfxError as error:
                errors.append(str(error))
        elif document["approval"]["status"] == "pending":
            plan = mb_ops.plan_ops(mb.load_kb(root, "memory-bank"), document["ops"]) if (root / "memory-bank").is_dir() else None
            if plan is not None:
                warnings += plan.errors
    return errors, warnings


def run_validate(args: argparse.Namespace) -> int:
    root, _ = context(args)
    status = EXIT_OK
    for name in args.files:
        path = (Path(name) if Path(name).is_absolute() else root / name)
        if not path.is_file() and Path(name).is_file():
            path = Path(name).resolve()
        document = load_object(path)
        errors = schema_errors(document)
        warnings: List[str] = []
        if not errors:
            more_errors, warnings = semantic(root, path, document)
            errors += more_errors
        label = "%s (%s)" % (name, document.get("kind"))
        if errors:
            status = EXIT_FAIL
            print("INVALID %s" % label)
            for error in errors[:15]:
                print("  - %s" % error)
        else:
            print("VALID %s" % label)
        for warning in warnings[:10]:
            print("  warning: %s" % warning)
    return status


def _present(root: Path, folders: Tuple[str, ...], relative: str) -> bool:
    return any((root / folder / relative).is_file() for folder in folders)


def run_doctor(args: argparse.Namespace) -> int:
    root, wf = context(args)
    rows: List[Tuple[str, str, str]] = []

    def add(status: str, name: str, detail: str) -> None:
        rows.append((status, name, detail))

    add("ok" if sys.version_info >= (3, 9) else "FAIL", "python", sys.version.split()[0] + " (3.9 or newer needed)")
    add("ok" if contracts.jsonschema_available() else "FAIL", "jsonschema", "available" if contracts.jsonschema_available() else "missing: pip install -r requirements.txt")
    try:
        for kind in KINDS:
            contracts.load_schema(kind)
        add("ok", "contracts", "%d schemas load" % len(KINDS))
    except WfxError as error:
        add("FAIL", "contracts", str(error))
    if wf is None:
        add("warn", "agent-workflow", "wf.py not found (looked in the project skills folders and next to the suite); pass --wf or set WF_PY")
    else:
        version = wfbridge.wf_version(root, wf)
        add("ok" if wfbridge.version_supported(version) else "FAIL", "agent-workflow", "%s at %s%s" % (
            version, wf, "" if wfbridge.version_supported(version) else " (wfx %s supports major version %d)" % (__version__, wfbridge.SUPPORTED_MAJOR)))
    add("ok", "project root", str(root))
    kb_dir = root / args.kb_dir
    if kb_dir.is_dir():
        errors, warnings = mb.lint_kb(mb.load_kb(root, args.kb_dir))
        add("FAIL" if errors else "ok" if not warnings else "warn", "memory bank", "%s: %d error(s), %d warning(s)" % (args.kb_dir, len(errors), len(warnings)))
    else:
        add("info", "memory bank", "%s does not exist yet (`wfx mb init`)" % args.kb_dir)
    for skill in ("memory-bank", "reflection-loop", "orchestrator"):
        add("ok" if _present(root, SKILL_FOLDERS, "%s/SKILL.md" % skill) else "info", "skill %s" % skill, "installed" if _present(root, SKILL_FOLDERS, "%s/SKILL.md" % skill) else "not installed in this project")
    for agent in ("memory-keeper", "evaluator", "optimizer", "orchestrator"):
        add("ok" if _present(root, AGENT_FOLDERS, "%s.agent.md" % agent) else "info", "agent %s" % agent, "installed" if _present(root, AGENT_FOLDERS, "%s.agent.md" % agent) else "not installed in this project")
    width = max(len(name) for _, name, _ in rows)
    for status, name, detail in rows:
        print("%-5s %s  %s" % (status, name.ljust(width), detail))
    return EXIT_FAIL if any(status == "FAIL" for status, _, _ in rows) else EXIT_OK


def run_render_agents(args: argparse.Namespace) -> int:
    root, _ = context(args)
    source = Path(args.source) if args.source else None
    if source is None:
        for candidate in ("agents", ".github/agents", ".claude/agents"):
            if (root / candidate / "orchestrator.agent.md").is_file() or (root / candidate / "memory-keeper.agent.md").is_file():
                source = root / candidate
                break
    if source is None:
        raise WfxError("no folder with the wfx agent files found (agents/, .github/agents/): pass --source DIR")
    source = source if source.is_absolute() else root / source
    out = Path(args.out) if args.out else None
    if out is not None and not out.is_absolute():
        out = root / out
    results = render.render_directory(source, out)
    for name, state in results.items():
        print("%s: %s" % (name, state))
    print("wrote %d file(s) to %s" % (len(results), out) if out else "dry run: nothing written (add --out DIR; the source is never overwritten)")
    return EXIT_OK


def register(subparsers: "argparse._SubParsersAction") -> None:
    render_parser = subparsers.add_parser("render-agents", help="render the wfx agent files for the Copilot harness (tool aliases, no handoffs)")
    render_parser.add_argument("--harness", required=True, choices=["copilot"], help="target harness profile (local is the shipped form)")
    render_parser.add_argument("--source", help="folder with the wfx *.agent.md files (default: agents/ or .github/agents/)")
    render_parser.add_argument("--out", help="write the rendered files here (must differ from the source)")
    add_common(render_parser)
    render_parser.set_defaults(func=run_render_agents)
    doctor = subparsers.add_parser("doctor", help="check the environment (python, jsonschema, wf, Memory Bank, installed pieces)")
    add_common(doctor, kb=True, wf=True)
    doctor.set_defaults(func=run_doctor)
    validate = subparsers.add_parser("validate", help="validate wfx sidecars (review, change-seed, kb-pack, request-packet, ...)")
    validate.add_argument("files", nargs="+", help="JSON files to validate")
    add_common(validate)
    validate.set_defaults(func=run_validate)
