"""Shared pieces of the wfx command modules: common options, root/wf resolution and output helpers."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Optional, Tuple

from wfxlib import wfbridge
from wfxlib.common import DEFAULT_KB_DIR, EXIT_OK, resolve_root


def add_common(parser: argparse.ArgumentParser, *, json_flag: bool = False, kb: bool = False, wf: bool = False) -> None:
    parser.add_argument("--root", help="project root (default: nearest workflow/git root)")
    if kb:
        parser.add_argument("--kb-dir", default=DEFAULT_KB_DIR, help="Memory Bank folder, relative to the root (default %(default)s)")
    if wf:
        parser.add_argument("--wf", help="path of agent-workflow's wf.py (default: found automatically or WF_PY)")
    if json_flag:
        parser.add_argument("--json", action="store_true", help="machine-readable output")


def context(args: argparse.Namespace) -> Tuple[Path, Optional[Path]]:
    root = resolve_root(getattr(args, "root", None))
    found = wfbridge.find_wf(root, getattr(args, "wf", None)) if hasattr(args, "wf") else None
    return root, found


def emit(args: argparse.Namespace, payload: Any, text: str = "") -> int:
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    elif text:
        print(text)
    return EXIT_OK
