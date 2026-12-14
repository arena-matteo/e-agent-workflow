"""Evaluator-Optimizer engine: dossier, review validation, loop gate, change seed and Memory Bank learnings.

The *Evaluator* (an agent) reads a **dossier**: a generated, deterministic summary of one delivered agent-workflow task
(approved plan, reports, evidence, delivered files, integrity of every artifact, Memory Bank constraints) and writes a
**review**. This module checks the review, decides whether the loop should stop (**gate**) and turns open findings into a
**change seed**: the input of the standard agent-workflow change path (Promptizer -> Prompter -> Planner -> Executor).
Nothing here edits project files and nothing approves anything.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from wfxlib import mb, mb_ops, wfbridge
from wfxlib.common import (
    CONTEXT_SUBDIR, REFLECTION_SUBDIR, WORKFLOW_DIR, WfxError, all_files, canonical_digest, clean_rel, create_set,
    first_sentence, in_scope, is_within, json_text, latest_file, load_object, rel_posix, scan_secrets, sha256_bytes,
    sha256_file, sub_dir, task_dir, task_rel, utc_now,
)
from wfxlib.contracts import require_valid, schema_errors

VERDICT_RANK = {"APPROVE": 0, "APPROVE_WITH_RESERVATIONS": 1, "CHANGES_REQUESTED": 2, "BLOCKED": 3}
SEVERITY_RANK = {"blocker": 3, "major": 2, "minor": 1, "info": 0}


def _default_max_iterations() -> int:
    try:
        value = int(os.environ.get("WFX_MAX_ITERATIONS", "3"))
    except ValueError:
        return 3
    return value if value >= 1 else 3


DEFAULT_MAX_ITERATIONS = _default_max_iterations()
MAX_TEXT_BYTES = 512 * 1024
PLAN_APPROVED_RE = re.compile(r"^plan\.r(\d+)\.approved\.json$")
BRIEF_RE = re.compile(r"^brief\.r(\d+)\.json$")
REVIEW_RE = re.compile(r"^review(?:\.([a-z][a-z0-9-]*))?\.r(\d+)\.json$")
TEST_PATH_RE = re.compile(r"(^|/)(tests?|spec|__tests__)(/|$)|(^|/)test_[^/]*$|_test\.[A-Za-z0-9]+$|\.(test|spec)\.[A-Za-z0-9]+$")


def reflection_dir(root: Path, slug: str) -> Path:
    return sub_dir(root, slug, REFLECTION_SUBDIR)


# --------------------------------------------------------------------------- dossier

def latest_approved_plan(directory: Path) -> Optional[Tuple[int, Path]]:
    best: Optional[Tuple[int, Path]] = None
    if directory.is_dir():
        for entry in directory.iterdir():
            match = PLAN_APPROVED_RE.match(entry.name)
            if match and entry.is_file() and (best is None or int(match.group(1)) > best[0]):
                best = (int(match.group(1)), entry)
    return best


def file_facts(root: Path, rel: str) -> Dict[str, Any]:
    path = root / rel
    if path.is_dir():
        return {"path": rel, "kind": "dir", "bytes": None, "lines": None, "sha256": None}
    if not path.is_file():
        return {"path": rel, "kind": "missing", "bytes": None, "lines": None, "sha256": None}
    data = path.read_bytes()
    lines = None
    if len(data) <= MAX_TEXT_BYTES and b"\0" not in data[:8000]:
        lines = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    return {"path": rel, "kind": "file", "bytes": len(data), "lines": lines, "sha256": sha256_bytes(data)}


def _fallback_steps(root: Path, directory: Path, plan: Dict[str, Any], plan_rel: str) -> Dict[str, Dict[str, Any]]:
    states: Dict[str, Dict[str, Any]] = {}
    for step in plan["payload"]["steps"]:
        found = all_files(directory, "report.%s" % step["id"])
        state, report, cycles = "pending", None, None
        if found:
            number, path = found[-1]
            document = load_object(path)
            references = {item["id"]: item["path"] for item in document.get("artifacts", [])}
            plan_ref = references.get(document.get("payload", {}).get("plan_ref"))
            state = document["payload"]["status"] if plan_ref == plan_rel else "STALE"
            report = rel_posix(path, root)
            cycles = document["payload"].get("correction_cycles")
        states[step["id"]] = {"state": state, "report": report, "correction_cycles": cycles, "carried_from": None}
    return states


def list_reviews(root: Path, slug: str) -> List[Dict[str, Any]]:
    """Every readable review of the task: ``path``, ``revision``, ``iteration``, ``lens``, ``verdict``, ``doc``."""
    directory = reflection_dir(root, slug)
    reviews: List[Dict[str, Any]] = []
    if not directory.is_dir():
        return reviews
    for entry in sorted(directory.iterdir()):
        match = REVIEW_RE.match(entry.name)
        if not match or not entry.is_file():
            continue
        try:
            document = load_object(entry)
        except WfxError:
            continue
        if document.get("kind") != "review":
            continue
        findings = [item for item in document.get("findings", []) if isinstance(item, dict) and item.get("status") == "open"]
        reviews.append({
            "path": rel_posix(entry, root), "revision": int(match.group(2)), "lens": document.get("lens", "general"),
            "iteration": document.get("iteration", 0), "verdict": document.get("verdict", ""),
            "open_blocker": sum(1 for item in findings if item.get("severity") == "blocker"),
            "open_major": sum(1 for item in findings if item.get("severity") == "major"), "doc": document,
        })
    return reviews


def assemble_dossier(root: Path, slug: str, wf: Optional[Path], validate: bool = True) -> Dict[str, Any]:
    """The dossier of the current delivery state, without ``revision`` and ``created_at`` (see ``build_dossier``).

    ``validate=False`` skips the ``wf validate`` runs: enough to compute the ``source_digest`` quickly.
    """
    root = Path(root).resolve()
    directory = task_dir(root, slug)
    if not directory.is_dir():
        raise WfxError("task %s not found below %s/" % (slug, WORKFLOW_DIR))
    found = latest_approved_plan(directory)
    if found is None:
        raise WfxError("task %s has no approved plan: nothing is delivered yet" % slug)
    plan_path = found[1]
    plan_rel = rel_posix(plan_path, root)
    plan = load_object(plan_path)
    plan_sha = sha256_file(plan_path)
    notes: List[str] = []
    status: Optional[Dict[str, Any]] = None
    if wf is not None:
        try:
            status = wfbridge.wf_status(root, wf, slug)
        except WfxError as error:
            notes.append("wf status unavailable: %s" % error)
    states: Dict[str, Dict[str, Any]]
    steps_source = "fallback"
    if status and isinstance(status.get("plan"), dict) and status["plan"].get("path") == plan_rel:
        states = {item["id"]: item for item in status["plan"]["steps"]}
        steps_source = "wf"
    else:
        if status and isinstance(status.get("plan"), dict):
            notes.append("a newer plan (%s) exists; step states are derived from the reports of %s" % (status["plan"].get("path"), plan_rel))
        elif wf is None:
            notes.append("wf.py was not found: step states are derived from the report files")
        states = _fallback_steps(root, directory, plan, plan_rel)

    steps: List[Dict[str, Any]] = []
    reports: Dict[str, Dict[str, Any]] = {}
    for step in plan["payload"]["steps"]:
        info = states.get(step["id"], {})
        report_rel = info.get("report")
        report_sha, changed = None, []
        if report_rel and (root / report_rel).is_file():
            report = load_object(root / report_rel)
            reports[step["id"]] = report
            report_sha = sha256_file(root / report_rel)
            changed = list(report.get("payload", {}).get("changed_paths", []))
        steps.append({
            "id": step["id"], "action": step.get("action"), "paths": step.get("paths", []), "depends_on": step.get("depends_on", []),
            "state": info.get("state", "pending"), "report": report_rel, "report_sha256": report_sha,
            "correction_cycles": info.get("correction_cycles"), "changed_paths": changed, "carried_from": info.get("carried_from"),
        })

    signals: List[Dict[str, Any]] = []

    def signal(kind: str, severity: str, text: str, refs: Sequence[str] = ()) -> None:
        signals.append({"id": "S%d" % (len(signals) + 1), "kind": kind, "severity_hint": severity, "text": text, "refs": list(refs)})

    criteria: List[Dict[str, Any]] = []
    for criterion in plan["acceptance_criteria"]:
        step_ids = [step["id"] for step in plan["payload"]["steps"] if criterion["id"] in step["acceptance_refs"]]
        results: List[Dict[str, Any]] = []
        for step_id in step_ids:
            for result in reports.get(step_id, {}).get("payload", {}).get("results", []):
                if result["criterion_ref"] != criterion["id"]:
                    continue
                item: Dict[str, Any] = {"step": step_id, "status": result["status"], "evidence": result["evidence"], "evidence_ref": None}
                reference = result.get("evidence_ref")
                if reference:
                    target = root / reference["path"]
                    exists = target.is_file()
                    current = exists and sha256_file(target) == reference["sha256"]
                    item["evidence_ref"] = {"path": reference["path"], "sha256": reference["sha256"], "exists": exists, "current": current}
                    if not current:
                        signal("evidence-stale" if exists else "evidence-missing", "blocker",
                               "Evidence file %s of %s/%s is %s." % (reference["path"], step_id, criterion["id"], "changed since the report" if exists else "missing"),
                               [criterion["id"], step_id])
                    if exists:
                        try:
                            evidence = load_object(target)
                        except WfxError:
                            evidence = {}
                        item["evidence_summary"] = {key: evidence.get(key) for key in ("command", "exit_code", "match_result", "timed_out")}
                        approved = criterion["verification"]["instruction"]
                        if evidence.get("command") not in (None, approved):
                            signal("evidence-command-mismatch", "major",
                                   "The evidence of %s/%s was produced by a command different from the approved check." % (step_id, criterion["id"]),
                                   [criterion["id"], step_id])
                results.append(item)
        verdicts = [item["status"] for item in results]
        status_value = "NOT_RUN" if not results else "FAIL" if "FAIL" in verdicts else "BLOCKED" if "BLOCKED" in verdicts else "PASS"
        if status_value != "PASS":
            signal("criterion-%s" % status_value.lower().replace("_", "-"), "blocker" if status_value in ("FAIL", "BLOCKED") else "major",
                   "Criterion %s has no passing result (%s)." % (criterion["id"], status_value), [criterion["id"]])
        criteria.append({
            "id": criterion["id"], "condition": criterion["condition"], "verification": criterion["verification"],
            "steps": step_ids, "status": status_value, "results": results,
        })

    allowed = list(plan["scope"]["allowed_paths"])
    by_path: Dict[str, List[str]] = {}
    for step in steps:
        if step["state"] == "PASS":
            for item in step["changed_paths"]:
                by_path.setdefault(item, []).append(step["id"])
    delivered: List[Dict[str, Any]] = []
    for item, step_ids in sorted(by_path.items()):
        facts = file_facts(root, item)
        facts["steps"] = step_ids
        facts["in_scope"] = in_scope(item, allowed)
        delivered.append(facts)
        if not facts["in_scope"]:
            signal("scope-violation", "blocker", "%s was changed but is outside the approved scope." % item, [item])
        if facts["kind"] == "missing":
            signal("delivered-missing", "major", "%s is listed in a report but no longer exists." % item, [item])
    if delivered and not any(TEST_PATH_RE.search(item["path"]) for item in delivered):
        signal("tests-not-touched", "info", "No delivered file looks like a test: check how the behaviour is covered.", [])
    for step in steps:
        if isinstance(step["correction_cycles"], int) and step["correction_cycles"] >= 3:
            signal("high-retries", "minor", "Step %s needed %d correction cycles." % (step["id"], step["correction_cycles"]), [step["id"]])

    integrity: Dict[str, Any]
    if wf is None or not validate:
        reason = "wf.py was not found: the artifacts were not validated" if wf is None else "validation skipped"
        integrity = {"checked": False, "all_ok": None, "reason": reason, "artifacts": []}
        if wf is None:
            signal("integrity-unchecked", "minor", reason, [])
    else:
        chain: List[Tuple[str, bool]] = [(plan_rel, True)]
        cursor: Optional[Dict[str, Any]] = plan
        for _ in range(2):
            predecessor = (cursor or {}).get("predecessor")
            if not isinstance(predecessor, dict) or not (root / predecessor["path"]).is_file():
                break
            chain.append((predecessor["path"], False))
            cursor = load_object(root / predecessor["path"])
        chain += [(step["report"], False) for step in steps if step["report"]]
        checked = []
        for rel, needs_approval in chain:
            ok, messages = wfbridge.wf_validate(root, wf, rel, needs_approval)
            checked.append({"path": rel, "ok": ok, "errors": [] if ok else messages})
        all_ok = all(item["ok"] for item in checked)
        integrity = {"checked": True, "all_ok": all_ok, "reason": None if all_ok else "wf validate failed for %d artifact(s)" % sum(1 for item in checked if not item["ok"]), "artifacts": checked}
        if not all_ok:
            signal("integrity-failed", "blocker", integrity["reason"], [item["path"] for item in checked if not item["ok"]])

    change: List[Dict[str, Any]] = []
    certificate_hashes: List[List[Optional[str]]] = []
    if status and isinstance(status.get("change"), dict):
        for record in status["change"].get("records", []):
            change.append({"revision": record.get("revision"), "record": record.get("record"), "certificate": record.get("certificate"), "verdict": record.get("verdict")})
            if record.get("certificate") and (root / record["certificate"]).is_file():
                certificate_hashes.append([record["certificate"], sha256_file(root / record["certificate"])])
            if record.get("verdict") == "NOT_CERTIFIED":
                signal("change-not-certified", "blocker", "The change certificate %s says NOT_CERTIFIED." % record.get("certificate"), [record.get("certificate") or ""])
            elif record.get("verdict") == "CERTIFIED_WITH_RESERVATIONS":
                signal("change-reservations", "major", "The change certificate %s carries reservations that need a human decision." % record.get("certificate"), [record.get("certificate") or ""])
            elif record.get("certificate") is None:
                signal("change-uncertified", "major", "The change record %s has no certificate yet." % record.get("record"), [record.get("record") or ""])

    kb_section: Dict[str, Any] = {"pack": None, "drift": "none", "constraints": [], "frozen_paths": [], "verification": [], "frozen_violations": []}
    pack_found = mb.latest_pack(root, slug)
    if pack_found is not None:
        pack = load_object(pack_found[1])
        envelope = pack.get("envelope", {})
        kb_section.update({
            "pack": {"path": rel_posix(pack_found[1], root), "sha256": sha256_file(pack_found[1]), "revision": pack_found[0]},
            "constraints": list(envelope.get("constraints", [])), "frozen_paths": list(envelope.get("frozen_paths", [])),
            "verification": list(envelope.get("verification", [])),
        })
        try:
            kb_section["drift"] = mb.drift(root, slug)["status"]
        except WfxError:
            kb_section["drift"] = "unknown"
        for item in delivered:
            if any(is_within(item["path"], frozen) for frozen in kb_section["frozen_paths"]):
                kb_section["frozen_violations"].append(item["path"])
                signal("frozen-touched", "blocker", "%s overlaps a frozen path of the Memory Bank." % item["path"], [item["path"]])
        if kb_section["drift"] == "stale":
            signal("kb-drift", "minor", "The Memory Bank changed after the pack of this task was frozen.", [kb_section["pack"]["path"]])

    history = {"reviews": [
        {key: item[key] for key in ("path", "revision", "iteration", "lens", "verdict", "open_blocker", "open_major")}
        for item in list_reviews(root, slug)
    ]}
    digest = canonical_digest({
        "plan": plan_sha, "steps": [[step["id"], step["report_sha256"]] for step in steps],
        "delivered": [[item["path"], item["sha256"]] for item in delivered], "certificates": certificate_hashes,
    })
    return {
        "kind": "review-dossier", "version": "1.0", "task_id": slug, "mode": "delivery",
        "objective": plan["intent"]["objective"],
        "workflow": {
            "phase": (status or {}).get("phase"), "steps_source": steps_source,
            "approved_plan": {"path": plan_rel, "revision": found[0], "sha256": plan_sha},
            "risk": (plan.get("payload") or {}).get("risk"), "steps": steps,
            "blockers": list((status or {}).get("blockers", [])), "notes": notes + list((status or {}).get("notes", [])), "change": change,
        },
        "scope": plan["scope"], "criteria": criteria, "delivered": delivered, "integrity": integrity, "kb": kb_section,
        "signals": signals, "history": history, "source_digest": digest,
    }


def render_dossier_md(document: Dict[str, Any], number: int) -> str:
    plan = document["workflow"]["approved_plan"]
    steps = document["workflow"]["steps"]
    lines = [
        "# Review dossier - task %s (r%d)" % (document["task_id"], number), "",
        "<!-- generated by `wfx reflect dossier`: the read-only input of the Evaluator; the JSON next to it is the contract -->", "",
        "- Objective: %s" % document["objective"],
        "- Approved plan: `%s` (revision %d, sha256 `%s`)" % (plan["path"], plan["revision"], plan["sha256"][:12]),
        "- Workflow phase: %s; steps passed: %d/%d (source: %s)" % (
            document["workflow"]["phase"], sum(1 for step in steps if step["state"] == "PASS"), len(steps), document["workflow"]["steps_source"]),
        "- Artifact integrity: %s" % ("all %d validated with `wf validate --check-files`" % len(document["integrity"]["artifacts"])
                                     if document["integrity"]["all_ok"] else document["integrity"]["reason"] or "not checked"),
        "- Memory Bank pack: %s (drift: %s)" % ((document["kb"]["pack"] or {}).get("path", "none"), document["kb"]["drift"]),
        "- Source digest: `%s`" % document["source_digest"], "",
    ]
    if document["signals"]:
        lines += ["## Signals to address", "", "Deterministic observations; confirm or dismiss each one in the review.", ""]
        lines += ["- **%s** `%s` (%s): %s" % (item["id"], item["kind"], item["severity_hint"], item["text"]) for item in document["signals"]]
        lines.append("")
    lines += ["## Trace matrix", "", "| criterion | condition | check | steps | status | evidence |", "|---|---|---|---|---|---|"]
    for item in document["criteria"]:
        evidence = "; ".join(
            "%s: %s" % (result["step"], (result.get("evidence_summary") or {}).get("exit_code", result["evidence"][:40])) for result in item["results"]) or "-"
        lines.append("| %s | %s | `%s` | %s | %s | %s |" % (
            item["id"], item["condition"].replace("|", "\\|"), item["verification"].get("instruction", "").replace("|", "\\|")[:80],
            ", ".join(item["steps"]), item["status"], evidence.replace("|", "\\|")))
    lines += ["", "## Steps", "", "| step | state | cycles | report | changed paths |", "|---|---|---|---|---|"]
    for step in steps:
        lines.append("| %s | %s | %s | %s | %s |" % (step["id"], step["state"], step["correction_cycles"], step["report"] or "-", ", ".join(step["changed_paths"]) or "-"))
    lines += ["", "## Delivered files", "", "| path | lines | bytes | sha256 | steps | in scope |", "|---|---|---|---|---|---|"]
    for item in document["delivered"]:
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            item["path"], item["lines"], item["bytes"], (item["sha256"] or "-")[:12], ", ".join(item["steps"]), "yes" if item["in_scope"] else "NO"))
    if document["kb"]["constraints"] or document["kb"]["frozen_paths"]:
        lines += ["", "## Memory Bank constraints to enforce", ""]
        lines += ["- %s" % item for item in document["kb"]["constraints"]]
        lines += ["- Frozen path: `%s`" % item for item in document["kb"]["frozen_paths"]]
    if document["workflow"]["change"]:
        lines += ["", "## Change assurance", ""]
        lines += ["- r%s: record `%s`, certificate `%s`, verdict %s" % (item["revision"], item["record"], item["certificate"], item["verdict"]) for item in document["workflow"]["change"]]
    if document["history"]["reviews"]:
        lines += ["", "## Earlier reviews", ""]
        lines += ["- `%s` iteration %s, lens %s: %s (open blocker %s, major %s)" % (
            item["path"], item["iteration"], item["lens"], item["verdict"], item["open_blocker"], item["open_major"]) for item in document["history"]["reviews"]]
    lines += [
        "", "## How to review", "",
        "1. Read each delivered file; cite findings with `location.path`, `lines` and the file `sha256` above.",
        "2. Assess every criterion of the trace matrix exactly once (`criteria_assessment`).",
        "3. Follow `skills/reflection-loop/references/rubric.md`; write `review.r<N>.json` from `skills/reflection-loop/templates/review.template.json`.",
        "4. Do not modify any project file: improvements travel as findings and become a change through the workflow.", "",
    ]
    return "\n".join(lines)


def build_dossier(root: Path, slug: str, wf: Optional[Path]) -> Tuple[int, List[Path], Dict[str, Any]]:
    document = assemble_dossier(root, slug, wf)

    def builder(number: int) -> Dict[str, str]:
        full = dict(document, revision=number, created_at=utc_now())
        ordered = {key: full[key] for key in ("kind", "version", "task_id", "revision", "created_at", "mode")}
        ordered.update({key: value for key, value in full.items() if key not in ordered})
        require_valid(ordered, "review-dossier", "the generated dossier")
        return {".json": json_text(ordered), ".md": render_dossier_md(ordered, number)}

    number, created = create_set(reflection_dir(root, slug), "dossier", builder)
    return number, created, load_object(created[0])


def latest_dossier(root: Path, slug: str) -> Optional[Tuple[int, Path, Dict[str, Any]]]:
    found = latest_file(reflection_dir(root, slug), "dossier")
    return None if found is None else (found[0], found[1], load_object(found[1]))


# --------------------------------------------------------------------------- review checks

def fingerprint(finding: Dict[str, Any]) -> str:
    words = " ".join(re.findall(r"[a-z0-9]+", finding["title"].lower()))
    where = (finding.get("location") or {}).get("path", "")
    return sha256_bytes(("%s|%s|%s" % (finding["category"], where, words)).encode("utf-8"))[:12]


def _texts(value: Any) -> List[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _texts(item)]
    if isinstance(value, list):
        return [text for item in value for text in _texts(item)]
    return []


def open_findings(review: Dict[str, Any], severities: Sequence[str] = ("blocker", "major")) -> List[Dict[str, Any]]:
    return [item for item in review["findings"] if item["status"] == "open" and item["severity"] in severities]


def validate_review(root: Path, review: Dict[str, Any], dossier: Optional[Dict[str, Any]] = None) -> Tuple[List[str], List[str]]:
    """``(errors, warnings)``: schema, consistency with the dossier, verdict rules and secrets."""
    errors = schema_errors(review, "review")
    if errors:
        return errors, []
    root = Path(root).resolve()
    warnings: List[str] = []
    reference = review["dossier"]
    if dossier is None:
        path = root / reference["path"]
        if not path.is_file():
            return ["dossier not found: %s" % reference["path"]], []
        if sha256_file(path) != reference["sha256"]:
            errors.append("the dossier file changed after the review was written (sha256 mismatch)")
        dossier = load_object(path)
    if dossier.get("task_id") != review["task_id"]:
        errors.append("the review and its dossier belong to different tasks")
    if dossier.get("source_digest") != reference["source_digest"]:
        errors.append("the review's source_digest does not match its dossier")
    wanted = [item["id"] for item in dossier["criteria"]]
    got = [item["criterion_ref"] for item in review["criteria_assessment"]]
    for missing in [item for item in wanted if item not in got]:
        errors.append("criteria_assessment lacks criterion %s" % missing)
    for unknown in sorted({item for item in got if item not in wanted}):
        errors.append("criteria_assessment names unknown criterion %s" % unknown)
    for repeated in sorted({item for item in got if got.count(item) > 1}):
        errors.append("criterion %s is assessed more than once" % repeated)
    ids = [item["id"] for item in review["findings"]]
    for repeated in sorted({item for item in ids if ids.count(item) > 1}):
        errors.append("finding id %s is used more than once" % repeated)
    for finding in review["findings"]:
        label = "finding %s" % finding["id"]
        if finding["severity"] in ("blocker", "major") and finding["status"] == "open":
            if not finding.get("evidence"):
                errors.append("%s: a blocker or major finding needs evidence (what was observed and how)" % label)
            if not finding.get("location") and not finding.get("criterion_refs"):
                errors.append("%s: give a location or the criteria it breaks" % label)
        for ref in finding.get("criterion_refs", []):
            if ref not in wanted:
                errors.append("%s: unknown criterion %s" % (label, ref))
        location = finding.get("location")
        if location:
            target = root / location["path"]
            if not target.exists():
                warnings.append("%s: %s does not exist" % (label, location["path"]))
            elif location.get("sha256") and target.is_file() and sha256_file(target) != location["sha256"]:
                warnings.append("%s: %s changed since the finding was written" % (label, location["path"]))
    learning_ids = [item["id"] for item in review["kb_learnings"]]
    for repeated in sorted({item for item in learning_ids if learning_ids.count(item) > 1}):
        errors.append("learning id %s is used more than once" % repeated)
    gap_ids = [item["id"] for item in review["test_assessment"]["gaps"]]
    for repeated in sorted({item for item in gap_ids if gap_ids.count(item) > 1}):
        errors.append("test gap id %s is used more than once" % repeated)

    verdict = review["verdict"]
    open_serious = open_findings(review)
    open_minor = open_findings(review, ("minor",))
    statuses = {item["status"] for item in review["criteria_assessment"]}
    failing = "NOT_MET" in statuses or "PARTIAL" in statuses
    unverifiable = "UNVERIFIABLE" in statuses
    blocking_signals = [item for item in dossier.get("signals", []) if item["severity_hint"] == "blocker"]
    integrity_ok = dossier["integrity"]["all_ok"] is True
    if verdict == "APPROVE":
        if open_serious:
            errors.append("APPROVE with open blocker/major findings (%s)" % ", ".join(item["id"] for item in open_serious))
        if failing:
            errors.append("APPROVE while a criterion is NOT_MET or PARTIAL")
        if unverifiable:
            errors.append("APPROVE while a criterion is UNVERIFIABLE: use APPROVE_WITH_RESERVATIONS")
        if not integrity_ok:
            errors.append("APPROVE while the artifacts were not validated (%s): use APPROVE_WITH_RESERVATIONS or BLOCKED" % (dossier["integrity"]["reason"] or "unchecked"))
        if blocking_signals:
            errors.append("APPROVE while the dossier has blocker signals (%s)" % ", ".join(item["id"] for item in blocking_signals))
    elif verdict == "APPROVE_WITH_RESERVATIONS":
        if open_serious or failing:
            errors.append("APPROVE_WITH_RESERVATIONS with open blocker/major findings or unmet criteria: use CHANGES_REQUESTED")
        if blocking_signals:
            errors.append("APPROVE_WITH_RESERVATIONS while the dossier has blocker signals (%s)" % ", ".join(item["id"] for item in blocking_signals))
        if not (unverifiable or open_minor or review["limits"] or not integrity_ok):
            errors.append("APPROVE_WITH_RESERVATIONS must say why: an open minor finding, an UNVERIFIABLE criterion or a limit")
    elif verdict == "CHANGES_REQUESTED":
        if not (open_serious or failing):
            errors.append("CHANGES_REQUESTED needs an open blocker/major finding or an unmet criterion")
    elif verdict == "BLOCKED" and not review["limits"]:
        errors.append("BLOCKED needs `limits` explaining what could not be evaluated")

    others = [item for item in list_reviews(root, review["task_id"]) if item["doc"].get("review_id") != review["review_id"]]
    this_revision = _dossier_revision(reference["path"])
    earlier = [item for item in others if _dossier_revision(item["doc"].get("dossier", {}).get("path", "")) < this_revision]
    expected = max((item["iteration"] for item in earlier), default=0) + 1
    if review["iteration"] != expected:
        errors.append("iteration is %d but the task history says %d" % (review["iteration"], expected))
    if earlier:
        last = max(item["iteration"] for item in earlier)
        pending = {(item["revision"], finding["id"]) for item in earlier if item["iteration"] == last for finding in open_findings(item["doc"])}
        covered = {tuple(_split_ref(ref["ref"])) for ref in review.get("previous_findings", [])}
        covered |= {tuple(_split_ref(item["prior_ref"])) for item in review["findings"] if item.get("prior_ref")}
        for revision, finding_id in sorted(pending - covered):
            warnings.append("previous finding %s@r%d is not accounted for (previous_findings or prior_ref)" % (finding_id, revision))
    for label in sorted({label for text in _texts(review) for label in scan_secrets(text)}):
        errors.append("the review looks like it contains a secret (%s); mask it" % label)
    if any("<FILL" in text for text in _texts(review)):
        errors.append("the review still contains an unresolved <FILL...> placeholder")
    return errors, warnings


def _split_ref(ref: str) -> Tuple[int, str]:
    finding_id, _, revision = ref.partition("@r")
    return int(revision or 0), finding_id


def _dossier_revision(path: str) -> int:
    match = re.search(r"dossier\.r(\d+)\.json$", path or "")
    return int(match.group(1)) if match else 0


# --------------------------------------------------------------------------- gate

def _open_prints(review: Dict[str, Any]) -> Set[str]:
    return {fingerprint(item) for item in open_findings(review)}


def gate(root: Path, slug: str, wf: Optional[Path], max_iterations: int = DEFAULT_MAX_ITERATIONS, current: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Recommendation of the loop (never a decision): ACCEPT, ACCEPT_WITH_RESERVATIONS, ITERATE, ESCALATE or RE-REVIEW.

    ``current`` is the freshly assembled dossier of the delivery when the caller already has it.
    """
    root = Path(root).resolve()
    result: Dict[str, Any] = {
        "task_id": slug, "recommendation": "RE-REVIEW", "reasons": [], "iteration": None, "max_iterations": max_iterations,
        "verdict": None, "counts": {}, "stalled": False, "resolved": 0, "reviews": [], "dossier": None, "stale": False,
    }
    latest = latest_dossier(root, slug)
    if latest is None:
        result["reasons"].append("no dossier yet: run `wfx reflect dossier %s`" % slug)
        return result
    number, path, dossier = latest
    result["dossier"] = rel_posix(path, root)
    current = current if current is not None else assemble_dossier(root, slug, wf, validate=False)
    if current["source_digest"] != dossier["source_digest"]:
        result.update(stale=True)
        result["reasons"].append("the delivery changed after the dossier r%d was generated: build a new dossier and review it again" % number)
        return result
    dossier_sha = sha256_file(path)
    matching = [item for item in list_reviews(root, slug) if item["doc"].get("dossier", {}).get("sha256") == dossier_sha]
    if not matching:
        result["reasons"].append("no review of dossier r%d yet" % number)
        return result
    problems: List[str] = []
    for item in matching:
        errors, _ = validate_review(root, item["doc"], dossier)
        problems += ["%s: %s" % (item["path"], error) for error in errors]
    if problems:
        result["reasons"] += problems[:8]
        return result
    iteration = max(item["iteration"] for item in matching)
    verdict = max((item["verdict"] for item in matching), key=lambda value: VERDICT_RANK[value])
    all_open = [finding for item in matching for finding in item["doc"]["findings"] if finding["status"] == "open"]
    counts = {name: sum(1 for finding in all_open if finding["severity"] == name) for name in SEVERITY_RANK}
    current_prints = {fingerprint(finding) for finding in all_open if finding["severity"] in ("blocker", "major")}
    previous = [item for item in list_reviews(root, slug) if item["iteration"] == iteration - 1]
    previous_prints: Set[str] = set()
    previous_refs: Dict[Tuple[int, str], str] = {}
    for item in previous:
        previous_prints |= _open_prints(item["doc"])
        for finding in open_findings(item["doc"]):
            previous_refs[(item["revision"], finding["id"])] = fingerprint(finding)
    referenced = {
        previous_refs[_split_ref(finding["prior_ref"])] for finding in all_open
        if finding["severity"] in ("blocker", "major") and finding.get("prior_ref") and _split_ref(finding["prior_ref"]) in previous_refs
    }
    still_open = (current_prints & previous_prints) | referenced
    resolved = previous_prints - still_open
    stalled = bool(previous_prints) and bool(current_prints) and not resolved
    result.update(
        iteration=iteration, verdict=verdict, counts=counts, stalled=stalled, resolved=len(resolved),
        reviews=[item["path"] for item in matching],
    )
    if verdict == "BLOCKED":
        recommendation, reason = "ESCALATE", "an evaluation was blocked: the human decides how to unblock it (feedback-loop R3/R4)"
    elif verdict == "CHANGES_REQUESTED":
        if iteration >= max_iterations:
            recommendation, reason = "ESCALATE", "iteration limit reached (%d of %d): stop iterating and decide (feedback-loop R3-R6)" % (iteration, max_iterations)
        elif stalled:
            recommendation, reason = "ESCALATE", "no progress: none of the %d blocker/major finding(s) of the previous iteration was resolved" % len(previous_prints)
        else:
            recommendation, reason = "ITERATE", "%d blocker and %d major finding(s) are open: send the seed through the change path" % (counts["blocker"], counts["major"])
    elif verdict == "APPROVE_WITH_RESERVATIONS":
        recommendation, reason = "ACCEPT_WITH_RESERVATIONS", "no blocker or major finding is open, but the reservations need an explicit human acceptance"
    else:
        recommendation, reason = "ACCEPT", "every criterion is met and no blocker or major finding is open"
    result["recommendation"] = recommendation
    result["reasons"].append(reason)
    return result


# --------------------------------------------------------------------------- change seed

def _next_brief_revision(directory: Path) -> int:
    highest = 0
    if directory.is_dir():
        for entry in directory.iterdir():
            match = BRIEF_RE.match(entry.name)
            if match:
                highest = max(highest, int(match.group(1)))
    return highest + 1


def _lens_suffix(lens: str) -> str:
    return "" if lens == "general" else "-" + lens


def make_seed(
    root: Path, slug: str, wf: Optional[Path], include_minor: bool = False,
) -> Tuple[int, List[Path], Dict[str, Any]]:
    root = Path(root).resolve()
    latest = latest_dossier(root, slug)
    if latest is None:
        raise WfxError("no dossier for %s: run `wfx reflect dossier` and have it reviewed first" % slug)
    dossier_number, dossier_path, dossier = latest
    dossier_sha = sha256_file(dossier_path)
    reviews = [item for item in list_reviews(root, slug) if item["doc"].get("dossier", {}).get("sha256") == dossier_sha]
    if not reviews:
        raise WfxError("no review of the latest dossier (r%d) yet" % dossier_number)
    for item in reviews:
        errors, _ = validate_review(root, item["doc"], dossier)
        if errors:
            raise WfxError("%s does not validate:\n%s" % (item["path"], "\n".join("  - " + error for error in errors[:6])))
    severities = ("blocker", "major", "minor") if include_minor else ("blocker", "major")
    selected: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for item in reviews:
        selected += [(item, finding) for finding in open_findings(item["doc"], severities)]
    gaps = [(item, gap) for item in reviews for gap in item["doc"]["test_assessment"]["gaps"]]
    if not selected:
        raise WfxError("nothing to change: no open %s finding (use --include-minor to seed minor ones)" % "/".join(severities))
    groups: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = {}
    for item, finding in selected:
        groups.setdefault(finding.get("change_kind", "fix"), []).append((item, finding))
    kind = next(name for name in ("fix", "change_request", "evolution") if name in groups)
    chosen = groups[kind]
    deferred = ["%s (%s) kept for a later change: %s" % (finding["id"], name, finding["title"])
                for name, members in groups.items() if name != kind for _, finding in members]
    rest = [name for name in ("minor", "info") if name not in severities]
    leftovers = [finding for item in reviews for finding in open_findings(item["doc"], rest)]
    deferred += ["%s (%s): %s" % (finding["id"], finding["severity"], finding["title"]) for finding in leftovers]

    plan = dossier["workflow"]["approved_plan"]
    artifacts: List[Dict[str, str]] = [{"id": "SD-PLAN", "path": plan["path"], "purpose": "Baseline approved plan of the change (revision %d)" % plan["revision"], "sha256": plan["sha256"]}]
    for step in dossier["workflow"]["steps"]:
        if step["report"] and step["report_sha256"]:
            artifacts.append({"id": "SD-RPT-%s" % step["id"], "path": step["report"], "purpose": "Report of step %s (baseline evidence)" % step["id"], "sha256": step["report_sha256"]})
    review_ids: Dict[str, str] = {}
    for item in reviews:
        artifact_id = "SD-REVIEW" + _lens_suffix(item["doc"]["lens"])
        review_ids[item["path"]] = artifact_id
        artifacts.append({"id": artifact_id, "path": item["path"], "purpose": "Review that found the issue (%s lens)" % item["doc"]["lens"], "sha256": sha256_file(root / item["path"])})
    artifacts.append({"id": "SD-DOSSIER", "path": rel_posix(dossier_path, root), "purpose": "Dossier the review is based on", "sha256": dossier_sha})
    if dossier["kb"]["pack"]:
        pack_document = load_object(root / dossier["kb"]["pack"]["path"])
        for item in pack_document["envelope"]["artifacts"]:  # the pack as the roles index it: the Markdown file with its digest
            target = root / item["path"]
            if not target.is_file() or sha256_file(target) != item["sha256"]:
                raise WfxError("the Memory Bank pack %s is missing or changed after it was written; restore it before seeding a change" % item["path"])
            artifacts.append(dict(item))
    facts = []
    for item, finding in chosen:
        prefix = "SD" + _lens_suffix(item["doc"]["lens"])
        where = (finding.get("location") or {}).get("path")
        facts.append({
            "id": "%s-%s" % (prefix, finding["id"]),
            "statement": "%s %s: %s - %s" % (finding["severity"], finding["category"], finding["title"], " ".join(finding["description"].split())[:300]),
            "source_ref": review_ids[item["path"]], "locator": "findings[%s]%s" % (finding["id"], " at %s" % where if where else ""),
        })

    conditions = {criterion["id"]: criterion["condition"] for criterion in dossier["criteria"]}
    expected_parts: List[str] = []
    for _, finding in chosen:
        for ref in finding.get("criterion_refs", []):
            text = "%s: %s" % (ref, conditions.get(ref, ""))
            if text not in expected_parts:
                expected_parts.append(text)
        if finding.get("recommendation") and finding["recommendation"] not in expected_parts:
            expected_parts.append(finding["recommendation"])
    observed = "; ".join("%s: %s" % (finding["id"], finding["title"]) for _, finding in chosen)
    change_criteria = []
    for position, (item, finding) in enumerate(chosen, 1):
        lens = item["doc"]["lens"]
        label = finding["id"] if lens == "general" else "%s (%s lens)" % (finding["id"], lens)
        hint = finding.get("verification_hint")
        verification = {"kind": hint.get("kind", "command"), "instruction": hint["instruction"], "expected_result": hint["expected_result"]} if hint else {
            "kind": "observation", "instruction": "Review confirms finding %s is resolved: %s" % (finding["id"], finding["title"]),
            "expected_result": finding.get("recommendation") or "The reviewer finds the problem gone and nothing else changed",
        }
        if hint and hint.get("match"):
            verification["match"] = hint["match"]
        change_criteria.append({"id": "CR%d" % position, "condition": "Finding %s is resolved: %s" % (label, finding["title"]), "verification": verification})
    regression: List[Dict[str, Any]] = []
    seen_instructions: Set[str] = set()
    for item in dossier["kb"]["verification"]:
        if item["command"] not in seen_instructions:
            seen_instructions.add(item["command"])
            verification = {"kind": "command", "instruction": item["command"], "expected_result": item["expected_result"]}
            if item.get("match"):
                verification["match"] = item["match"]
            regression.append({"id": "REG%d" % (len(regression) + 1), "condition": "Existing behaviour unchanged: %s" % (item.get("description") or item["id"]), "verification": verification})
    for criterion in dossier["criteria"]:
        check = criterion["verification"]
        if check.get("kind") == "command" and check.get("instruction") not in seen_instructions:
            seen_instructions.add(check["instruction"])
            verification = {"kind": "command", "instruction": check["instruction"], "expected_result": check["expected_result"]}
            if check.get("match"):
                verification["match"] = check["match"]
            regression.append({"id": "REG%d" % (len(regression) + 1), "condition": "Criterion %s still holds: %s" % (criterion["id"], criterion["condition"]), "verification": verification})
    affected: List[str] = []
    for _, finding in chosen:
        if finding.get("location") and clean_rel(finding["location"]["path"]) not in affected:
            affected.append(clean_rel(finding["location"]["path"]))
    for _, gap in gaps:
        if gap["target"] not in affected:
            affected.append(gap["target"])
    outside = [item for item in affected if not in_scope(item, dossier["scope"]["allowed_paths"])]
    note = "Run the same suite before (baseline) and after (post) the change; the commands above are the candidates."
    if outside:
        note += " Affected path(s) outside the approved scope: %s - extend the scope only with the human's explicit written authorization (change-assurance K8)." % ", ".join(outside)
    test_seeds = [{"id": "TS%d" % position, "target": gap["target"], "description": gap["description"], "suggested_check": gap["suggested_check"], "plan_role": "pin"}
                  for position, (_, gap) in enumerate(gaps, 1)]
    constraints = list(dossier["scope"]["constraints"]) + [item for item in dossier["kb"]["constraints"] if item not in dossier["scope"]["constraints"]]
    brief_revision = _next_brief_revision(task_dir(root, slug))
    iteration = max(item["iteration"] for item in reviews)

    def builder(number: int) -> Dict[str, str]:
        seed_rel = task_rel(slug, REFLECTION_SUBDIR, "change-seed.r%d.json" % number)
        handoff = render_handoff(slug, kind, plan, observed, expected_parts, affected, deferred, constraints, seed_rel, brief_revision)
        document = {
            "kind": "change-seed", "version": "1.0", "seed_id": "%s.seed.r%d" % (slug, number), "task_id": slug, "revision": number,
            "iteration": iteration, "created_at": utc_now(),
            "from_review": [{"path": item["path"], "sha256": sha256_file(root / item["path"]), "review_id": item["doc"]["review_id"]} for item in reviews],
            "change": {"kind": kind, "trigger": "Review %s: %d open finding(s) after delivery" % (", ".join(item["doc"]["review_id"] for item in reviews), len(chosen)),
                       "observed": observed[:900], "expected": "; ".join(expected_parts)[:900] or "The behaviour required by the approved criteria"},
            "baseline_plan": {"path": plan["path"], "revision": plan["revision"], "sha256": plan["sha256"]},
            "envelope": {"artifacts": artifacts, "facts": facts}, "affected_paths": affected,
            "candidate_criteria": {"change": change_criteria, "regression": regression}, "constraints": constraints,
            "out_of_scope": ["No change outside the findings listed here", "No change to files listed under frozen paths"] + list(dossier["kb"]["frozen_paths"]),
            "test_seeds": test_seeds, "regression_hint": {"suite_commands": [item["verification"]["instruction"] for item in regression], "note": note},
            "deferred": deferred, "promptizer_handoff": handoff,
        }
        require_valid(document, "change-seed", "the generated seed")
        return {".json": json_text(document), ".md": render_seed_md(document)}

    number, created = create_set(reflection_dir(root, slug), "change-seed", builder)
    return number, created, load_object(created[0])


def render_handoff(
    slug: str, kind: str, plan: Dict[str, Any], observed: str, expected: Sequence[str], affected: Sequence[str],
    deferred: Sequence[str], constraints: Sequence[str], seed_rel: str, brief_revision: int,
) -> str:
    lines = [
        "Task %s: this is a CHANGE to delivered work (kind=%s), not a new task. Keep the task slug and follow skills/change-assurance/SKILL.md." % (slug, kind),
        "Write the change brief to WORKFLOW_HANDOFFS/%s/brief.r%d.json (schema 2.0, start from `wf new brief %s`; replace every <FILL...> placeholder)." % (slug, brief_revision, slug),
        "Set payload.change {kind: %s, baseline_plan {path: %s, revision: %d}, trigger} and begin payload.summary with the line "
        "`CHANGE kind=%s task=%s baseline_plan=%s rev=%d`, then the trigger and observed vs expected." % (kind, plan["path"], plan["revision"], kind, slug, plan["path"], plan["revision"]),
        "Read the change seed %s: index the items of its envelope.artifacts as artifacts (copy them as they are, they carry real digests), copy only the facts you rely on from envelope.facts, "
        "and use candidate_criteria as the starting point of the CRn and REGn criteria that the Prompter will finalize." % seed_rel,
        "Observed: %s" % observed,
        "Expected: %s" % ("; ".join(expected) or "the behaviour required by the approved criteria"),
        "Candidate scope (affected paths): %s, plus WORKFLOW_HANDOFFS/%s/ (the change path needs the task folder in scope)" % (
            ", ".join(affected) or "to be decided from the findings", slug),
        "Constraints: %s" % ("; ".join(constraints) or "none recorded"),
    ]
    if deferred:
        lines.append("Out of scope for this change (deferred): %s" % "; ".join(deferred))
    lines.append("Do not write the implementation prompt, the plan or code.")
    return "\n".join(lines)


def render_seed_md(document: Dict[str, Any]) -> str:
    change = document["change"]
    lines = [
        "# Change seed - task %s (r%d, iteration %d)" % (document["task_id"], document["revision"], document["iteration"]), "",
        "<!-- generated by `wfx reflect seed`: input of the agent-workflow change path; the JSON next to it is the contract -->", "",
        "- Kind: `%s`" % change["kind"], "- Trigger: %s" % change["trigger"], "- Observed: %s" % change["observed"], "- Expected: %s" % change["expected"],
        "- Baseline plan: `%s` (revision %d)" % (document["baseline_plan"]["path"], document["baseline_plan"]["revision"]),
        "- Affected paths: %s" % (", ".join("`%s`" % item for item in document["affected_paths"]) or "-"), "",
        "## Candidate criteria", "",
    ]
    for group in ("change", "regression"):
        for item in document["candidate_criteria"][group]:
            lines.append("- **%s** %s -> `%s` => %s" % (item["id"], item["condition"], item["verification"]["instruction"], item["verification"]["expected_result"]))
    if document["test_seeds"]:
        lines += ["", "## Test seeds (plan role `pin`)", ""]
        lines += ["- **%s** `%s`: %s -> `%s`" % (item["id"], item["target"], item["description"], item["suggested_check"]["instruction"]) for item in document["test_seeds"]]
    if document["deferred"]:
        lines += ["", "## Deferred", ""] + ["- %s" % item for item in document["deferred"]]
    lines += ["", "## Paste-ready text for the Promptizer", "", "```text", document["promptizer_handoff"], "```", ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------- learnings

def make_learning_proposal(root: Path, slug: str, kb_dir: str, author: str = "Optimizer") -> Dict[str, Any]:
    """A Memory Bank proposal built from the ``kb_learnings`` of the reviews of the latest dossier."""
    root = Path(root).resolve()
    latest = latest_dossier(root, slug)
    if latest is None:
        raise WfxError("no dossier for %s" % slug)
    dossier_sha = sha256_file(latest[1])
    reviews = [item for item in list_reviews(root, slug) if item["doc"].get("dossier", {}).get("sha256") == dossier_sha]
    learnings = [dict(entry, _review=item) for item in reviews for entry in item["doc"]["kb_learnings"]]
    if not learnings:
        raise WfxError("the reviews carry no kb_learnings")
    kb = mb.load_kb(root, kb_dir)
    ops, notes = mb_ops.ops_from_learnings(kb, learnings, slug)
    if not ops:
        raise WfxError("no learning could be mapped to the Memory Bank: %s" % "; ".join(notes))
    first = reviews[0]
    number, path, document = mb_ops.propose(
        root, slug, ops, rationale="Learnings of the review of task %s (iteration %d)" % (slug, first["iteration"]),
        author=author, kb_dir=kb_dir, origin=("review", first["path"]), evidence=[first["path"]])
    return {"revision": number, "path": rel_posix(path, root), "ops": len(ops), "notes": notes}
