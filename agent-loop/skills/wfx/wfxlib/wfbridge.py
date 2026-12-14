"""Bridge to the agent-workflow 2.x command line.

wfx never imports agent-workflow code. It finds ``wf.py``, runs it as a child process (so a future ``wf upgrade`` cannot
break an import) and reads only what its public interface documents: ``wf status --json``, ``wf next --json`` and
``wf validate``. Child processes get ``PYTHONDONTWRITEBYTECODE`` so that the template tree is never touched.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from wfxlib.common import STATE_DIR, WfxError, load_json

LAYOUT_SKILLS = ("skills", ".github/skills", ".claude/skills")
SUPPORTED_MAJOR = 2


def _candidates(root: Path) -> List[Path]:
    root = Path(root).resolve()  # one spelling of the root (Windows short 8.3 names, symlinks)
    found: List[Path] = []
    try:
        configured = load_json(root / STATE_DIR / "install.json")["layout"]["skills"]
        if isinstance(configured, str) and configured.strip():
            found.append(root / configured.strip() / "agent-workflow" / "wf.py")
    except (WfxError, KeyError, TypeError, OSError):
        pass
    found += [root / folder / "agent-workflow" / "wf.py" for folder in LAYOUT_SKILLS]
    found.append(Path(__file__).resolve().parents[2] / "agent-workflow" / "wf.py")  # the skills folder wfx itself is installed in
    suite_parent = Path(__file__).resolve().parents[4] if len(Path(__file__).resolve().parents) > 4 else None
    if suite_parent is not None and suite_parent.is_dir():
        found += sorted(suite_parent.glob("agent-workflow*/skills/agent-workflow/wf.py"))
    return found


def find_wf(root: Path, explicit: Optional[str] = None) -> Optional[Path]:
    """The ``wf.py`` to use: ``--wf``, ``WF_PY``, the project's skills folder, or the template next to the suite."""
    for value in (explicit, os.environ.get("WF_PY")):
        if value:
            path = Path(value)
            if path.is_file():
                return path.resolve()
            raise WfxError("wf.py not found at %s" % value)
    for candidate in _candidates(Path(root).resolve()):
        if candidate.is_file():
            return candidate.resolve()
    return None


def run_wf(root: Path, wf: Path, *args: str, timeout: float = 180.0) -> "subprocess.CompletedProcess[str]":
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    try:
        return subprocess.run(
            [sys.executable, "-B", str(wf), *args], cwd=str(root), env=environment, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        raise WfxError("cannot run %s: %s" % (wf, error)) from error


def wf_version(root: Path, wf: Path) -> Optional[str]:
    done = run_wf(root, wf, "version")
    match = re.search(r"(\d+\.\d+\.\d+)", done.stdout)
    return match.group(1) if done.returncode == 0 and match else None


def version_supported(version: Optional[str]) -> bool:
    return bool(version) and int(str(version).split(".")[0]) == SUPPORTED_MAJOR


def _json_command(root: Path, wf: Path, *args: str) -> Dict[str, Any]:
    done = run_wf(root, wf, *args, "--json", "--root", str(root))
    try:
        parsed = json.loads(done.stdout)
    except ValueError:
        raise WfxError("`wf %s` did not return JSON (exit %d): %s" % (" ".join(args), done.returncode, (done.stderr or done.stdout)[:300])) from None
    if not isinstance(parsed, dict):
        raise WfxError("`wf %s` returned something other than an object" % " ".join(args))
    return parsed


def wf_status(root: Path, wf: Path, slug: str) -> Dict[str, Any]:
    return _json_command(root, wf, "status", slug)


def wf_next(root: Path, wf: Path, slug: str) -> Dict[str, Any]:
    return _json_command(root, wf, "next", slug)


def wf_validate(root: Path, wf: Path, rel: str, require_approved_plan: bool = False) -> Tuple[bool, List[str]]:
    """``(ok, messages)`` of ``wf validate <rel> --check-files``; a blocked run (exit 2) counts as not ok."""
    args = ["validate", rel, "--check-files", "--root", str(root)]
    if require_approved_plan:
        args.append("--require-approved-plan")
    done = run_wf(root, wf, *args)
    text = (done.stdout + "\n" + done.stderr).strip()
    messages = [line.strip() for line in text.splitlines() if line.strip()][:6]
    return done.returncode == 0, messages
