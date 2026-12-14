"""Shared helpers of the wfx companion CLI (standard library only, Python >= 3.9).

Conventions mirror the agent-workflow 2.x tools on purpose (same slug rules, same project-root rule, same
``WORKFLOW_HANDOFFS/<slug>/`` layout, raw-byte SHA-256 for files that an envelope indexes) so that both command lines
agree on where a task lives. Nothing here imports agent-workflow code: the two tools only meet through files and the
public ``wf`` command line.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_BLOCKED = 2

WORKFLOW_DIR = "WORKFLOW_HANDOFFS"
STATE_DIR = ".agent-workflow"
DEFAULT_KB_DIR = "memory-bank"
CONTEXT_SUBDIR = "context"
REFLECTION_SUBDIR = "reflection"
ORCHESTRATION_SUBDIR = "orchestration"

SLUG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_WINDOWS_RESERVED = frozenset(
    ["con", "prn", "aux", "nul"] + ["com%d" % n for n in range(1, 10)] + ["lpt%d" % n for n in range(1, 10)]
)


class WfxError(Exception):
    """A user-facing problem: the command is blocked and exits with code 2."""


class ExistsError(WfxError):
    """A create-only file already exists."""


# --------------------------------------------------------------------------- time

def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")


def valid_timestamp(value: Any) -> bool:
    return isinstance(value, str) and bool(TIMESTAMP_RE.match(value))


# --------------------------------------------------------------------------- slugs and paths

def valid_slug(slug: Any) -> bool:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug) or ".." in slug or slug.endswith("."):
        return False
    return slug.split(".", 1)[0].lower() not in _WINDOWS_RESERVED


def require_slug(slug: Any) -> str:
    if not valid_slug(slug):
        raise WfxError("invalid task slug %r (letters, digits, '.', '_' or '-'; at most 64 characters)" % (slug,))
    return str(slug)


_BAD_COMPONENT_RE = re.compile(r'[<>:"|?*\x00-\x1f]')
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def clean_rel(value: Any, what: str = "path") -> str:
    """A safe workspace-relative POSIX path (``\\`` accepted); ``WfxError`` otherwise."""
    if not isinstance(value, str) or not value.strip():
        raise WfxError("%s must be a non-empty relative path" % what)
    text = value.strip().replace("\\", "/")
    if text.startswith("/") or _DRIVE_RE.match(text):
        raise WfxError("%s must be relative to the project root: %r" % (what, value))
    parts: List[str] = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise WfxError("%s must not contain '..': %r" % (what, value))
        if _BAD_COMPONENT_RE.search(part):
            raise WfxError("%s contains characters that are not allowed in a path: %r" % (what, value))
        parts.append(part)
    if not parts:
        raise WfxError("%s must be a non-empty relative path" % what)
    return "/".join(parts)


def rel_posix(path: Any, root: Any) -> str:
    """``path`` relative to ``root`` with ``/`` separators; ``ValueError`` when it is outside."""
    return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()


def resolve_within(root: Any, relative: Any) -> Path:
    base = Path(root).resolve()
    candidate = (base / str(relative)).resolve()
    if candidate != base and base not in candidate.parents:
        raise WfxError("path escapes the project: %s" % (relative,))
    return candidate


def in_scope(target: str, allowed_paths: Iterable[str]) -> bool:
    return any(
        target == allowed.rstrip("/") or target.startswith(allowed.rstrip("/") + "/")
        for allowed in allowed_paths
    )


def paths_overlap(first: str, second: str) -> bool:
    """True when one path is the other or lies below it (directory-prefix semantics)."""
    a, b = first.strip("/"), second.strip("/")
    return bool(a) and bool(b) and (a == b or a.startswith(b + "/") or b.startswith(a + "/"))


def is_within(child: str, parent: str) -> bool:
    """True when ``child`` is ``parent`` or lies below it."""
    a, b = child.strip("/"), parent.strip("/")
    return bool(a) and bool(b) and (a == b or a.startswith(b + "/"))


def find_project_root(start: Any = None) -> Path:
    """Same rule as ``wf``: nearest ancestor with ``.agent-workflow/install.json`` or ``WORKFLOW_HANDOFFS``,
    else the nearest git root, else ``start``."""
    origin = Path(start if start is not None else Path.cwd()).resolve()
    git_root: Optional[Path] = None
    for candidate in [origin] + list(origin.parents):
        if (candidate / STATE_DIR / "install.json").is_file() or (candidate / WORKFLOW_DIR).is_dir():
            return candidate
        if git_root is None and (candidate / ".git").exists():
            git_root = candidate
    return git_root or origin


def resolve_root(value: Any = None) -> Path:
    if value is not None:
        root = Path(str(value)).resolve()
        if not root.is_dir():
            raise WfxError("project root %s is not a directory" % value)
        return root
    return find_project_root()


def task_dir(root: Any, slug: str) -> Path:
    require_slug(slug)
    return Path(root).resolve() / WORKFLOW_DIR / slug


def sub_dir(root: Any, slug: str, name: str) -> Path:
    return task_dir(root, slug) / name


def task_rel(slug: str, *parts: str) -> str:
    return "/".join((WORKFLOW_DIR, slug) + parts)


# --------------------------------------------------------------------------- hashing and text

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Any) -> str:
    digest = hashlib.sha256()
    with open(str(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_newlines(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def normalized_sha256_bytes(data: bytes) -> str:
    """SHA-256 of text with CRLF/CR folded to LF: stable across ``autocrlf`` checkouts (used for the live KB)."""
    return hashlib.sha256(normalize_newlines(data)).hexdigest()


def normalized_sha256_file(path: Any) -> str:
    return normalized_sha256_bytes(Path(path).read_bytes())


def read_text(path: Any) -> str:
    return Path(path).read_text(encoding="utf-8-sig")


def canonical_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def canonical_digest(obj: Any) -> str:
    return sha256_bytes(canonical_bytes(obj))


def json_text(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def load_json(path: Any) -> Any:
    try:
        return json.loads(read_text(path))
    except OSError as error:
        raise WfxError("cannot read %s: %s" % (path, error)) from error
    except ValueError as error:
        raise WfxError("%s is not valid JSON: %s" % (path, error)) from error


def load_object(path: Any) -> Dict[str, Any]:
    document = load_json(path)
    if not isinstance(document, dict):
        raise WfxError("%s is not a JSON object" % (path,))
    return document


# --------------------------------------------------------------------------- writing

def _encode(text: Any) -> bytes:
    if isinstance(text, bytes):
        return text
    return str(text).replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def write_new(path: Any, text: Any) -> Path:
    """Create ``path`` (LF newlines) and fail instead of overwriting: every wfx artifact is create-only."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = open(str(target), "xb")
    except FileExistsError:
        raise ExistsError("refusing to overwrite %s" % target) from None
    try:
        with handle:
            handle.write(_encode(text))
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
    except BaseException:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    return target


def write_atomic(path: Any, text: Any, newline: str = "\n") -> None:
    """Replace ``path`` through a temporary sibling (only for generated or human-approved KB files).

    The text is normalised to LF and then written with ``newline`` (``"\\r\\n"`` keeps a CRLF file CRLF).
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = _encode(text)
    if newline != "\n":
        data = data.replace(b"\n", newline.encode("ascii"))
    temporary = target.with_name(target.name + ".wfx-tmp")
    temporary.write_bytes(data)
    os.replace(str(temporary), str(target))


_REVISION_TEMPLATE = r"^%s\.%s(\d+)\."


def next_revision(directory: Path, stem: str, tag: str = "r") -> int:
    pattern = re.compile(_REVISION_TEMPLATE % (re.escape(stem), re.escape(tag)))
    highest = 0
    if directory.is_dir():
        for entry in directory.iterdir():
            match = pattern.match(entry.name)
            if match:
                highest = max(highest, int(match.group(1)))
    return highest + 1


def create_set(
    directory: Path,
    stem: str,
    builder: Callable[[int], Dict[str, str]],
    tag: str = "r",
) -> Tuple[int, List[Path]]:
    """Create ``<stem>.<tag><N><suffix>`` for every suffix ``builder(N)`` returns, with the next free ``N``.

    A collision (another person or process took ``N`` meanwhile) rolls back what was created and tries ``N + 1``.
    """
    number = next_revision(directory, stem, tag)
    for _ in range(50):
        files = builder(number)
        created: List[Path] = []
        try:
            for suffix, text in files.items():
                created.append(write_new(directory / ("%s.%s%d%s" % (stem, tag, number, suffix)), text))
            return number, created
        except ExistsError:
            for path in created:
                try:
                    path.unlink()
                except OSError:
                    pass
            number += 1
    raise WfxError("could not allocate a revision for %s in %s" % (stem, directory))


def latest_file(directory: Path, stem: str, suffix: str = ".json", tag: str = "r") -> Optional[Tuple[int, Path]]:
    pattern = re.compile(r"^%s\.%s(\d+)%s$" % (re.escape(stem), re.escape(tag), re.escape(suffix)))
    best: Optional[Tuple[int, Path]] = None
    if directory.is_dir():
        for entry in directory.iterdir():
            match = pattern.match(entry.name)
            if match and entry.is_file() and (best is None or int(match.group(1)) > best[0]):
                best = (int(match.group(1)), entry)
    return best


def all_files(directory: Path, stem: str, suffix: str = ".json", tag: str = "r") -> List[Tuple[int, Path]]:
    pattern = re.compile(r"^%s\.%s(\d+)%s$" % (re.escape(stem), re.escape(tag), re.escape(suffix)))
    found: List[Tuple[int, Path]] = []
    if directory.is_dir():
        for entry in directory.iterdir():
            match = pattern.match(entry.name)
            if match and entry.is_file():
                found.append((int(match.group(1)), entry))
    return sorted(found)


# --------------------------------------------------------------------------- secrets

_SECRET_PATTERNS: Sequence[Tuple[str, "re.Pattern[str]"]] = (
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("secret assignment", re.compile(
        r"(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)\b\s*[:=]\s*[\"']?"
        r"(?![*xX._#-]{6,}[\"']?(?:\s|$))[^\s\"'<>{}$()]{8,}")),
)


def scan_secrets(text: str) -> List[str]:
    """Labels of the secret-looking patterns found (never the values themselves)."""
    return [label for label, pattern in _SECRET_PATTERNS if pattern.search(text)]


# --------------------------------------------------------------------------- misc

def first_sentence(text: str, limit: int = 240) -> str:
    flat = " ".join(text.split())
    match = re.match(r"^(.+?[.!?])(\s|$)", flat)
    sentence = match.group(1) if match else flat
    return sentence if len(sentence) <= limit else sentence[: limit - 1].rstrip() + "…"


def approver_name() -> str:
    for key in ("WFX_APPROVER", "WF_APPROVER"):
        if os.environ.get(key):
            return os.environ[key]
    try:
        import getpass
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return "unknown"
