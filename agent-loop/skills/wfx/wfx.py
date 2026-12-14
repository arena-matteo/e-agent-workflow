#!/usr/bin/env python3
"""wfx - companion command line of agent-workflow 2.x: Memory Bank, Evaluator-Optimizer loop and Orchestrator.

    python skills/wfx/wfx.py doctor
    python skills/wfx/wfx.py mb init | lint | index | pack | drift | context | propose | approve | apply
    python skills/wfx/wfx.py reflect dossier | gate | seed | learn
    python skills/wfx/wfx.py orch init | optimize | status | next | decide | iterate | close
    python skills/wfx/wfx.py validate <wfx sidecar>...

Standard library only (Python >= 3.9); `pip install -r requirements.txt` adds jsonschema for validation, as for `wf`.
Exit codes: 0 ok, 1 findings or failed verification, 2 blocked or usage error.
wfx reads and writes only files of its own and talks to `wf` through its public command line.
"""
from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path
from typing import List, Optional, Tuple

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from wfxlib.common import EXIT_BLOCKED, WfxError  # noqa: E402

COMMAND_MODULES = (
    "wfxlib.cmd_core",     # doctor, validate
    "wfxlib.cmd_mb",       # Memory Bank
    "wfxlib.cmd_reflect",  # Evaluator-Optimizer
    "wfxlib.cmd_orch",     # Orchestrator
)


def _utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def build_parser() -> Tuple[argparse.ArgumentParser, List[Tuple[str, Exception]]]:
    parser = argparse.ArgumentParser(prog="wfx", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    problems: List[Tuple[str, Exception]] = []
    for name in COMMAND_MODULES:
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError as error:
            if error.name == name:
                continue  # this installation does not ship the module
            problems.append((name, error))
            continue
        except Exception as error:  # a broken module must not take the whole CLI down
            problems.append((name, error))
            continue
        module.register(subparsers)
    return parser, problems


def main(argv: Optional[List[str]] = None) -> int:
    _utf8_streams()
    parser, problems = build_parser()
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    for name, error in problems:
        print("WARNING: command module %s is unavailable: %s: %s" % (name, type(error).__name__, error), file=sys.stderr)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help()
        return EXIT_BLOCKED
    try:
        return int(func(args) or 0)
    except WfxError as error:
        print("BLOCKED: %s" % error, file=sys.stderr)
        return EXIT_BLOCKED
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
