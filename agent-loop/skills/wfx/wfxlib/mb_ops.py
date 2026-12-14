"""Memory Bank change control: propose -> approve (human) -> apply.

Nothing writes the Memory Bank directly. A *proposal* (create-only JSON next to the task) lists small structural
operations; a human approves the exact content (the approval is bound to a digest, like ``wf approve``); only then can
``apply`` run. Every operation can carry the SHA-256 of the file it was written against, so two people proposing against
different versions are told apart instead of silently overwriting each other.
"""
from __future__ import annotations

import copy
import difflib
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from wfxlib import kbtext, mb
from wfxlib.common import (
    CONTEXT_SUBDIR, DEFAULT_KB_DIR, WfxError, approver_name, canonical_digest, clean_rel, create_set, first_sentence,
    json_text, load_object, normalized_sha256_bytes, rel_posix, scan_secrets, sha256_file, sub_dir, task_rel, today,
    utc_now, write_atomic, write_new,
)
from wfxlib.contracts import require_valid

PROPOSALS_SUBDIR = "proposals"
ADR_TEMPLATE = Path(__file__).resolve().parents[2] / "memory-bank" / "templates" / "adr.template.md"
HISTORY_DIR = ".history"
LEARNING_TARGETS = {
    "lesson": ("conventions.md", "Lessons learned", "CONV"),
    "convention": ("conventions.md", "Conventions", "CONV"),
    "constraint": ("safety.md", "Constraints", "SAFE"),
    "progress": ("progress.md", "Done", None),
    "issue": ("progress.md", "Known issues", None),
    "context": ("active-context.md", "Recent changes", None),
}


def proposals_dir(root: Path, slug: str) -> Path:
    return sub_dir(root, slug, CONTEXT_SUBDIR) / PROPOSALS_SUBDIR


def proposal_digest(document: Dict[str, Any]) -> str:
    """Digest of the reviewable content (everything except the volatile ``created_at`` and the ``approval`` block)."""
    return canonical_digest({key: value for key, value in document.items() if key not in ("created_at", "approval")})


# --------------------------------------------------------------------------- planning the operations

@dataclass
class FileChange:
    rel: str
    before: Optional[str]
    after: str
    newline: str
    before_sha256: Optional[str]

    @property
    def created(self) -> bool:
        return self.before is None


@dataclass
class Plan:
    changes: Dict[str, FileChange] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)

    def diff(self) -> str:
        parts: List[str] = []
        for change in self.changes.values():
            parts.append("".join(difflib.unified_diff(
                (change.before or "").splitlines(True), change.after.splitlines(True),
                fromfile=change.rel + (" (new)" if change.created else " (current)"), tofile=change.rel + " (proposed)", n=1)))
        return "\n".join(parts)


def kb_target(kb: mb.Kb, value: str) -> str:
    rel = clean_rel(value, "operation file")
    parts = rel.split("/")
    if not rel.endswith(".md") or rel in (mb.ENTRY_FILE, mb.INDEX_FILE):
        raise WfxError("%s is not a Memory Bank entry file" % rel)
    if any(part in mb.SKIP_DIRS or part.startswith(".") for part in parts[:-1]):
        raise WfxError("%s is inside a reserved folder" % rel)
    return rel


def _fact_ids(text: str) -> Set[str]:
    return {fact.id for fact in kbtext.extract_facts(text)}


def plan_ops(kb: mb.Kb, ops: Sequence[Dict[str, Any]], rebase: bool = False) -> Plan:
    plan = Plan()
    texts: Dict[str, Optional[str]] = {}
    newlines: Dict[str, str] = {}
    shas: Dict[str, Optional[str]] = {}
    explicit_updated: Set[str] = set()
    for number, op in enumerate(ops, 1):
        label = "op %d (%s)" % (number, op.get("op"))
        try:
            rel = kb_target(kb, op["file"])
        except WfxError as error:
            plan.errors.append("%s: %s" % (label, error))
            continue
        path = kb.abs_dir / rel
        if rel not in texts:
            if path.is_file():
                raw = path.read_bytes()
                shas[rel] = normalized_sha256_bytes(raw)
                text = raw.decode("utf-8-sig")
                newlines[rel] = "\r\n" if "\r\n" in text else "\n"
                texts[rel] = text.replace("\r\n", "\n")
            else:
                shas[rel], newlines[rel], texts[rel] = None, "\n", None
            expected = op.get("expect_sha256")
            if expected and shas[rel] is not None and shas[rel] != expected and not rebase:
                plan.errors.append(
                    "%s: %s changed since the proposal was written (expected %s…, found %s…); write a new proposal "
                    "or apply with --rebase after checking the section anchors" % (label, rel, expected[:8], shas[rel][:8]))
        kind = op["op"]
        current = texts[rel]
        try:
            if kind == "add_file":
                if current is not None:
                    raise WfxError("%s already exists (add_file never overwrites)" % rel)
                meta, _, _ = kbtext.split_front_matter(op["content"])
                if meta is None:
                    raise WfxError("the new entry has no front matter")
                missing = [key for key in ("id", "title", "kind", "summary", "updated") if not str(meta.get(key, "")).strip()]
                if missing:
                    raise WfxError("the new entry lacks front matter field(s): %s" % ", ".join(missing))
                if meta["kind"] not in mb.KINDS:
                    raise WfxError("kind %r is not one of %s" % (meta["kind"], ", ".join(mb.KINDS)))
                if any(entry.id == meta["id"] for entry in kb.entries):
                    raise WfxError("an entry with id %r already exists" % meta["id"])
                texts[rel] = op["content"].replace("\r\n", "\n")
            elif current is None:
                raise WfxError("%s does not exist" % rel)
            elif kind == "append_section":
                texts[rel] = kbtext.append_to_section(current, op["heading"], op["text"])
            elif kind == "replace_section":
                texts[rel] = kbtext.replace_section_body(current, op["heading"], op["text"])
            elif kind == "set_field":
                if op["field"] == "updated":
                    explicit_updated.add(rel)
                texts[rel] = kbtext.set_front_matter_field(current, op["field"], op["value"])
            else:
                raise WfxError("unknown operation")
        except WfxError as error:
            plan.errors.append("%s: %s" % (label, error))
    existing: Dict[str, str] = {}
    for entry in kb.entries:
        for fact in entry.facts:
            existing[fact.id] = entry.rel
    claimed: Dict[str, str] = {}
    for rel, after in texts.items():
        if after is None:
            continue
        before = None
        path = kb.abs_dir / rel
        if path.is_file():
            before = path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
        if before is not None and after != before and rel not in explicit_updated:
            after = kbtext.set_front_matter_field(after, "updated", today())
        if before == after:
            continue
        before_ids = _fact_ids(before) if before else set()
        for fact_id in _fact_ids(after) - before_ids:
            owner = existing.get(fact_id) or claimed.get(fact_id)
            if owner and owner != rel:
                plan.errors.append("%s: fact id %s is already used in %s" % (rel, fact_id, owner))
            claimed[fact_id] = rel
        for label in scan_secrets(after):
            plan.errors.append("%s: the result looks like it contains a secret (%s)" % (rel, label))
        plan.changes[rel] = FileChange(rel, before, after, newlines.get(rel, "\n"), shas.get(rel))
    return plan


# --------------------------------------------------------------------------- learnings -> operations

def slugify(text: str, limit: int = 40) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    slug = ""
    for word in words:
        candidate = word if not slug else "%s-%s" % (slug, word)
        if len(candidate) > limit:
            break
        slug = candidate
    return slug or "-".join(words)[:limit].strip("-") or "decision"


def next_adr_number(kb: mb.Kb, taken: Sequence[int] = ()) -> int:
    numbers = list(taken)
    for entry in kb.entries:
        match = re.match(r"^adr-(\d+)$", entry.id) or re.search(r"ADR-(\d+)", entry.rel)
        if match:
            numbers.append(int(match.group(1)))
    return max(numbers, default=0) + 1


def next_fact_id(kb: mb.Kb, prefix: str, taken: Dict[str, int]) -> str:
    highest = taken.get(prefix, 0)
    pattern = re.compile(r"^%s-(\d+)$" % re.escape(prefix))
    for entry in kb.entries:
        for fact in entry.facts:
            match = pattern.match(fact.id)
            if match:
                highest = max(highest, int(match.group(1)))
    taken[prefix] = highest + 1
    return "%s-%d" % (prefix, highest + 1)


def adr_content(number: int, statement: str, tags: Sequence[str] = ("decision",)) -> str:
    try:
        template = ADR_TEMPLATE.read_text(encoding="utf-8")
    except OSError as error:
        raise WfxError("cannot read the ADR template %s: %s" % (ADR_TEMPLATE, error)) from error
    title = first_sentence(statement, 80).rstrip(".")
    values = {
        "{{id}}": "adr-%04d" % number, "{{title}}": kbtext.render_value(title),
        "{{summary}}": kbtext.render_value(first_sentence(statement, 160)), "{{tags}}": ", ".join(tags),
        "{{date}}": today(), "{{statement}}": " ".join(statement.split()), "{{fact_id}}": "ADR%d-1" % number,
    }
    text = template.replace("\r\n", "\n")
    for key, value in values.items():
        text = text.replace(key, value)
    text = text.replace("# Decision Record: %s" % kbtext.render_value(title), "# Decision Record: %s" % title)
    return text


def ops_from_learnings(kb: mb.Kb, learnings: Sequence[Dict[str, Any]], slug: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Map review learnings to proposal operations; ``(ops, notes)`` where notes explain what could not be mapped."""
    ops: List[Dict[str, Any]] = []
    notes: List[str] = []
    taken_facts: Dict[str, int] = {}
    taken_adr: List[int] = []
    for item in learnings:
        kind, statement = item["type"], " ".join(item["statement"].split())
        if kind == "decision":
            number = next_adr_number(kb, taken_adr)
            taken_adr.append(number)
            ops.append({"op": "add_file", "file": "decisions/ADR-%04d-%s.md" % (number, slugify(statement)), "content": adr_content(number, statement)})
            continue
        file, heading, prefix = LEARNING_TARGETS[kind]
        entry = kb.by_rel(file)
        if entry is None or not kbtext.has_section(entry.text, heading):
            notes.append("learning %s (%s) skipped: %s has no '%s' section" % (item["id"], kind, file, heading))
            continue
        line = "- [%s] %s (%s)" % (next_fact_id(kb, prefix, taken_facts), statement, slug) if prefix else "- %s (%s)" % (statement, slug)
        ops.append({"op": "append_section", "file": file, "heading": heading, "text": line})
    return ops, notes


# --------------------------------------------------------------------------- propose / approve / apply

def propose(
    root: Path, slug: str, ops: Sequence[Dict[str, Any]], *, rationale: str, author: str, kb_dir: str = DEFAULT_KB_DIR,
    origin: Optional[Tuple[str, str]] = None, evidence: Sequence[str] = (),
) -> Tuple[int, Path, Dict[str, Any]]:
    """Write ``kb-proposal.p<N>.json`` (create-only) after checking that the operations apply to the live Memory Bank."""
    kb = mb.load_kb(root, kb_dir)
    prepared: List[Dict[str, Any]] = []
    for op in ops:
        item = dict(op)
        if item.get("op") in ("append_section", "replace_section", "set_field") and "expect_sha256" not in item:
            try:
                target = kb.abs_dir / kb_target(kb, item["file"])
            except (WfxError, KeyError):
                target = None
            if target is not None and target.is_file():
                item["expect_sha256"] = normalized_sha256_bytes(target.read_bytes())
        prepared.append(item)
    evidence_items = []
    for rel in evidence:
        clean = clean_rel(rel, "evidence path")
        path = Path(root) / clean
        if not path.is_file():
            raise WfxError("evidence file not found: %s" % clean)
        evidence_items.append({"path": clean, "sha256": sha256_file(path)})
    origin_doc = None
    if origin is not None:
        origin_path = Path(root) / clean_rel(origin[1], "origin path")
        if not origin_path.is_file():
            raise WfxError("origin file not found: %s" % origin[1])
        origin_doc = {"type": origin[0], "path": clean_rel(origin[1]), "sha256": sha256_file(origin_path)}

    def build(number: int) -> Dict[str, str]:
        document = {
            "kind": "kb-proposal", "version": "1.0", "proposal_id": "%s.kbp%d" % (slug, number), "task_id": slug,
            "revision": number, "created_at": utc_now(), "author": author, "rationale": rationale, "origin": origin_doc,
            "ops": prepared, "evidence": evidence_items, "approval": {"status": "pending", "evidence": None},
        }
        require_valid(document, "kb-proposal", "the proposal")
        plan = plan_ops(kb, prepared)
        if plan.errors:
            raise WfxError("the proposal does not apply to the Memory Bank:\n%s" % "\n".join("  - " + item for item in plan.errors))
        return {".json": json_text(document)}

    number, created = create_set(proposals_dir(root, slug), "kb-proposal", build, tag="p")
    return number, created[0], load_object(created[0])


def approved_sibling(path: Path) -> Path:
    return path.with_name(path.name[:-len(".json")] + ".approved.json")


MAX_REVIEW_LINES = 80


def review_text(document: Dict[str, Any]) -> str:
    """What the approver reads: every operation with its full text (long ones are cut, with a pointer to the file)."""
    lines = ["Proposal %s (task %s), by %s" % (document["proposal_id"], document["task_id"], document["author"]),
             "Rationale: %s" % document["rationale"], "Operations:"]
    for number, op in enumerate(document["ops"], 1):
        where = "%s > %s" % (op["file"], op["heading"]) if "heading" in op else op["file"]
        lines.append("  %d. %s %s" % (number, op["op"], where))
        detail = op["text"] if "text" in op else op["content"] if "content" in op else "%s = %s" % (op.get("field"), op.get("value"))
        body = str(detail).replace("\r\n", "\n").rstrip("\n").split("\n")
        lines.extend("     | " + line for line in body[:MAX_REVIEW_LINES])
        if len(body) > MAX_REVIEW_LINES:
            lines.append("     | ... %d more line(s): read them in the proposal file before approving" % (len(body) - MAX_REVIEW_LINES))
    lines.append("Digest: %s" % proposal_digest(document))
    return "\n".join(lines)


def approve(path: Path, *, approver: Optional[str], statement: Optional[str], confirm: Optional[str], source_ref: Optional[str]) -> Path:
    """Human step: write the approved snapshot next to the proposal (never run by an agent)."""
    path = Path(path)
    if path.name.endswith(".approved.json") or not path.name.endswith(".json"):
        raise WfxError("approve the draft proposal (kb-proposal.p<N>.json), not %s" % path.name)
    document = load_object(path)
    require_valid(document, "kb-proposal", path.name)
    if document["approval"]["status"] != "pending":
        raise WfxError("the proposal is not pending")
    digest = proposal_digest(document)
    print(review_text(document))
    if confirm is None:
        if not sys.stdin.isatty():
            raise WfxError("approval needs a person at a terminal. For a scripted run pass --confirm <first 8 characters of the digest> and --statement")
        confirm = input("Type the first 8 characters of the digest to approve exactly this proposal: ").strip()
        if statement is None:
            statement = input("Approval statement: ").strip()
    if confirm != digest[:8]:
        raise WfxError("the confirmation does not match the digest of the reviewed proposal (%s…)" % digest[:8])
    if not statement or not statement.strip():
        raise WfxError("an approval statement is required (--statement)")
    approved = copy.deepcopy(document)
    evidence: Dict[str, Any] = {
        "approved_by": approver or approver_name(), "approved_at": utc_now(), "statement": statement.strip(), "approved_sha256": digest,
    }
    if source_ref:
        evidence["source_ref"] = source_ref
    approved["approval"] = {"status": "approved", "evidence": evidence}
    return write_new(approved_sibling(path), json_text(approved))


def verify_approved(path: Path) -> Dict[str, Any]:
    document = load_object(path)
    require_valid(document, "kb-proposal", path.name)
    approval = document["approval"]
    if approval["status"] != "approved" or approval["evidence"] is None:
        raise WfxError("%s is not an approved snapshot" % path.name)
    if approval["evidence"]["approved_sha256"] != proposal_digest(document):
        raise WfxError("the approval is not bound to this content (digest mismatch)")
    draft = path.with_name(path.name.replace(".approved.json", ".json"))
    if draft != path and draft.is_file():
        reviewed = load_object(draft)
        if proposal_digest(reviewed) != approval["evidence"]["approved_sha256"]:
            raise WfxError("the approved snapshot differs from the reviewed draft %s" % draft.name)
    return document


def applied_path(path: Path, revision: int) -> Path:
    return path.with_name("kb-applied.p%d.json" % revision)


def apply_proposal(
    root: Path, path: Path, *, kb_dir: str = DEFAULT_KB_DIR, apply: bool = False, rebase: bool = False,
    applied_by: Optional[str] = None,
) -> Dict[str, Any]:
    root = Path(root).resolve()
    path = Path(path)
    if not path.name.endswith(".approved.json"):
        candidate = approved_sibling(path)
        if not candidate.is_file():
            raise WfxError("no approved snapshot next to %s: a human runs `wfx mb approve` first" % path.name)
        path = candidate
    document = verify_approved(path)
    record_path = applied_path(path, document["revision"])
    if record_path.exists():
        raise WfxError("%s was already applied (%s)" % (document["proposal_id"], record_path.name))
    kb = mb.load_kb(root, kb_dir)
    plan = plan_ops(kb, document["ops"], rebase=rebase)
    if plan.errors:
        raise WfxError("cannot apply %s:\n%s" % (document["proposal_id"], "\n".join("  - " + item for item in plan.errors)))
    summary = {
        "proposal": document["proposal_id"], "files": [change.rel for change in plan.changes.values()],
        "created": [change.rel for change in plan.changes.values() if change.created], "diff": plan.diff(), "applied": False,
    }
    if not apply:
        return summary
    baseline_errors = set(mb.lint_kb(kb, check_index=False)[0])
    history = kb.abs_dir / HISTORY_DIR / document["proposal_id"]
    originals: Dict[str, Optional[bytes]] = {}
    try:
        for change in plan.changes.values():
            target = kb.abs_dir / change.rel
            originals[change.rel] = target.read_bytes() if target.is_file() else None
            if originals[change.rel] is not None:
                backup = history / change.rel
                backup.parent.mkdir(parents=True, exist_ok=True)
                backup.write_bytes(originals[change.rel])  # type: ignore[arg-type]
            write_atomic(target, change.after, change.newline)
        fresh = mb.load_kb(root, kb_dir)
        errors = [item for item in mb.lint_kb(fresh, check_index=False)[0] if item not in baseline_errors]
        if errors:
            raise WfxError("the result does not lint:\n%s" % "\n".join("  - " + item for item in errors[:8]))
    except BaseException:
        for rel, raw in originals.items():
            target = kb.abs_dir / rel
            if raw is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(raw)
        raise
    index = mb.write_index(mb.load_kb(root, kb_dir), apply=True)
    files = []
    for change in plan.changes.values():
        target = kb.abs_dir / change.rel
        files.append({
            "path": rel_posix(target, root), "before_sha256": change.before_sha256,
            "after_sha256": normalized_sha256_bytes(target.read_bytes()),
        })
    record = {
        "kind": "kb-applied", "version": "1.0", "proposal_id": document["proposal_id"], "task_id": document["task_id"],
        "applied_at": utc_now(), "applied_by": applied_by or approver_name(),
        "proposal": {"path": rel_posix(path, root), "sha256": sha256_file(path)}, "files": files, "index_digest": index["digest"],
    }
    require_valid(record, "kb-applied", "the applied record")
    write_new(record_path, json_text(record))
    summary.update({"applied": True, "record": rel_posix(record_path, root)})
    return summary


def proposal_states(root: Path, slug: str) -> List[Dict[str, Any]]:
    """One row per draft proposal of the task: ``pending`` | ``approved`` | ``applied``."""
    directory = proposals_dir(root, slug)
    rows: List[Dict[str, Any]] = []
    if not directory.is_dir():
        return rows
    for path in sorted(directory.glob("kb-proposal.p*.json")):
        if path.name.endswith(".approved.json"):
            continue
        match = re.match(r"^kb-proposal\.p(\d+)\.json$", path.name)
        if not match:
            continue
        number = int(match.group(1))
        state = "pending"
        if applied_path(path, number).exists():
            state = "applied"
        elif approved_sibling(path).exists():
            state = "approved"
        rows.append({"revision": number, "path": rel_posix(path, root), "state": state})
    return rows
