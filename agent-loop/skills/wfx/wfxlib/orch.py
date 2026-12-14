"""Orchestrator engine: create-only ledger, optimized request (prompt optimizer), derived loop state and next action.

The Orchestrator coordinates three workers and never replaces a human gate:

    Memory Bank (context pack) -> agent-workflow (Promptizer -> Prompter -> Planner -> Executor) -> Evaluator/Optimizer

State is *derived* from the artifacts of the task (``wf status --json`` plus the wfx sidecars); the only things stored
are the human decisions and the loop boundaries, as create-only event files. The orchestrator therefore never keeps a
second, drifting copy of what the other tools already record.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from wfxlib import mb, mb_ops, reflect, wfbridge
from wfxlib.common import (
    CONTEXT_SUBDIR, DEFAULT_KB_DIR, ORCHESTRATION_SUBDIR, WORKFLOW_DIR, ExistsError, WfxError, approver_name, clean_rel,
    create_set, first_sentence, is_within, json_text, latest_file, load_object, read_text, rel_posix, require_slug,
    scan_secrets, sha256_bytes, sha256_file, sub_dir, task_dir, task_rel, utc_now, write_new,
)
from wfxlib.contracts import require_valid

EVENTS_SUBDIR = "events"
EVENT_RE = re.compile(r"^(\d{4,})-([a-z-]+)\.json$")
ARTIFACT_RE = re.compile(r"^(brief|prompt)\.r(\d+)\.json$")
PLAN_RE = re.compile(r"^plan\.r(\d+)(\.approved)?\.json$")
OUTCOMES = ("accept", "iterate", "escalate", "stop")
MAX_PROMPT_CHARS = 6000
WFX = "python skills/wfx/wfx.py"


def orch_dir(root: Path, slug: str) -> Path:
    return sub_dir(root, slug, ORCHESTRATION_SUBDIR)


# --------------------------------------------------------------------------- ledger

def read_events(root: Path, slug: str) -> List[Dict[str, Any]]:
    directory = orch_dir(root, slug) / EVENTS_SUBDIR
    events: List[Dict[str, Any]] = []
    if directory.is_dir():
        for entry in sorted(directory.iterdir()):
            if EVENT_RE.match(entry.name):
                events.append(load_object(entry))
    events.sort(key=lambda event: event.get("seq", 0))
    return events


def append_event(root: Path, slug: str, event_type: str, data: Dict[str, Any], actor: Optional[str] = None) -> Dict[str, Any]:
    directory = orch_dir(root, slug) / EVENTS_SUBDIR
    sequence = max((event["seq"] for event in read_events(root, slug)), default=0) + 1
    for _ in range(50):
        if directory.is_dir() and any(directory.glob("%04d-*.json" % sequence)):
            sequence += 1
            continue
        document = {
            "kind": "loop-event", "version": "1.0", "task_id": slug, "seq": sequence, "at": utc_now(),
            "actor": actor or approver_name(), "type": event_type, "data": data,
        }
        require_valid(document, "loop-event", "the event")
        try:
            write_new(directory / ("%04d-%s.json" % (sequence, event_type)), json_text(document))
            return document
        except ExistsError:
            sequence += 1
    raise WfxError("could not allocate an event number in %s" % directory)


def loop_context(events: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    opened = next((event for event in events if event["type"] == "loop-opened"), None)
    starts = [event for event in events if event["type"] == "iteration-started"]
    iteration = 1 + len(starts)
    start_at = (starts[-1] if starts else opened or {}).get("at", "")
    return {
        "opened": opened, "iteration": iteration, "start_at": start_at,
        "baseline_plan_revision": starts[-1]["data"].get("baseline_plan_revision", 0) if starts else 0,
        "closed": next((event for event in reversed(events) if event["type"] == "loop-closed"), None),
        "decision": next((event for event in reversed(events) if event["type"] == "decision" and event["data"]["iteration"] == iteration), None),
        "reservations": [event for event in events if event["type"] == "reservations-accepted" and event["at"] >= start_at],
        "kb_updates": [event for event in events if event["type"] == "kb-update" and event["at"] >= start_at],
    }


def open_loop(root: Path, slug: str, request_text: str, actor: Optional[str] = None) -> Dict[str, Any]:
    if any(event["type"] == "loop-opened" for event in read_events(root, slug)):
        raise WfxError("the loop of %s is already open" % slug)
    labels = scan_secrets(request_text)
    if labels:
        raise WfxError("the request looks like it contains a secret (%s); mask it first" % ", ".join(labels))
    if not request_text.strip():
        raise WfxError("the request is empty")
    return append_event(root, slug, "loop-opened", {"request": {"text": request_text.strip(), "sha256": sha256_bytes(request_text.strip().encode("utf-8"))}}, actor)


# --------------------------------------------------------------------------- optimized request (prompt optimizer)

def parse_accept(text: str, observation: bool = False) -> Dict[str, Any]:
    """``"COMMAND => EXPECTED"`` (or ``"CONDITION => OBSERVABLE RESULT"``) into an acceptance hint without id."""
    left, sep, right = text.partition("=>")
    if not sep or not left.strip() or not right.strip():
        raise WfxError("--accept expects 'COMMAND => EXPECTED RESULT', got %r" % text)
    left, right = left.strip(), right.strip()
    if observation:
        return {"condition": left, "verification": {"kind": "observation", "instruction": left, "expected_result": right}}
    verification: Dict[str, Any] = {"kind": "command", "instruction": left, "expected_result": right}
    match = re.search(r"exit(?:\s*code)?\s*[=:]?\s*(\d+)", right, re.I)
    if match:
        verification["match"] = {"exit_code": int(match.group(1))}
    return {"condition": "`%s` gives: %s" % (left, right), "verification": verification}


def _next_brief_revision(directory: Path) -> int:
    highest = 0
    if directory.is_dir():
        for entry in directory.iterdir():
            match = ARTIFACT_RE.match(entry.name)
            if match and match.group(1) == "brief":
                highest = max(highest, int(match.group(2)))
    return highest + 1


def _unique(items: Sequence[str]) -> List[str]:
    seen: List[str] = []
    for item in items:
        if item and item not in seen:
            seen.append(item)
    return seen


def quality_checks(
    optimized: Dict[str, Any], raw_text: str, frozen: Sequence[str], has_pack: bool, kb_present: bool, prompt: str, root: Path,
) -> List[Dict[str, Any]]:
    checks: List[Dict[str, Any]] = []

    def add(identifier: str, passed: bool, detail: str) -> None:
        checks.append({"id": identifier, "passed": bool(passed), "detail": detail})

    objective = optimized["objective"]
    add("objective", 8 <= len(objective) <= 400 and "\n" not in objective, "one line of 8-400 characters stating the single outcome")
    invalid: List[str] = []
    for item in optimized["scope"]["allowed_paths"]:
        try:
            clean_rel(item)
        except WfxError:
            invalid.append(item)
    add("scope-paths", not invalid, "allowed paths are workspace-relative (invalid: %s)" % ", ".join(invalid) if invalid else "allowed paths are workspace-relative")
    hits = [item for item in optimized["scope"]["allowed_paths"] if any(is_within(item, path) for path in frozen)]
    parents = [item for item in optimized["scope"]["allowed_paths"] if item not in hits and any(is_within(path, item) for path in frozen)]
    add("frozen-paths", not hits,
        "allowed paths inside a frozen path: %s" % ", ".join(hits) if hits else
        "no allowed path is inside a frozen path" + (" (%s contains frozen paths: keep step paths away from them)" % ", ".join(parents) if parents else ""))
    add("acceptance", bool(optimized["acceptance_hints"]), "at least one acceptance hint with a runnable check or an observable result")
    add("questions", len(optimized["blocking_questions"]) <= 1, "at most one blocking question")
    texts = [raw_text, prompt] + [json.dumps(optimized, ensure_ascii=False)]
    labels = sorted({label for text in texts for label in scan_secrets(text)})
    add("no-secrets", not labels, "secret-looking content: %s" % ", ".join(labels) if labels else "no secret-looking content")
    add("kb-context", has_pack or not kb_present, "a Memory Bank context pack exists for this iteration" if has_pack or not kb_present else "run `wfx mb pack` first: the Memory Bank has no pack for this iteration")
    add("length", len(prompt) <= MAX_PROMPT_CHARS, "the Promptizer prompt stays under %d characters (%d)" % (MAX_PROMPT_CHARS, len(prompt)))
    add("placeholders", "<FILL" not in json.dumps(optimized), "no unresolved <FILL> placeholder")
    if optimized["change"]:
        baseline = optimized["change"]["baseline_plan"]["path"]
        add("change-baseline", (root / baseline).is_file(), "the baseline plan %s exists" % baseline)
    return checks


def render_request_md(packet: Dict[str, Any], number: int) -> str:
    optimized = packet["optimized"]
    lines = [
        "# Optimized request - task %s (r%d, iteration %d)" % (packet["task_id"], number, packet["iteration"]), "",
        "<!-- generated by `wfx orch optimize`: the input of the Promptizer; the JSON next to it is the contract -->", "",
        "## Objective", "", optimized["objective"], "",
        "## Task class hint", "", "%s (the Promptizer confirms or corrects it)" % optimized["task_class_hint"], "",
    ]
    if optimized["change"]:
        change = optimized["change"]
        lines += ["## Change to delivered work", "", "- Kind: `%s`" % change["kind"], "- Trigger: %s" % change["trigger"],
                  "- Baseline plan: `%s` (revision %d)" % (change["baseline_plan"]["path"], change["baseline_plan"]["revision"]),
                  "- Change seed: `%s`" % change["seed"]["path"], ""]
    scope = optimized["scope"]
    lines += ["## Scope", "", "- Allowed paths: %s" % (", ".join("`%s`" % item for item in scope["allowed_paths"]) or "to be decided by the Promptizer from the request")]
    lines += ["- Exclusions: %s" % ("; ".join(scope["exclusions"]) or "none stated")]
    lines += ["- Constraints:"] + ["  - %s" % item for item in scope["constraints"]] + [""]
    lines += ["## Acceptance hints", "", "| id | condition | check | expected |", "|---|---|---|---|"]
    for item in optimized["acceptance_hints"]:
        check = item["verification"]
        lines.append("| %s | %s | `%s` | %s |" % (item["id"], item["condition"].replace("|", "\\|"), check["instruction"].replace("|", "\\|"), check["expected_result"].replace("|", "\\|")))
    lines += ["", "## Non-goals", ""] + (["- %s" % item for item in optimized["non_goals"]] or ["- none stated"])
    lines += ["", "## Assumptions to confirm", ""] + (["- [ASSUMPTION] %s" % item for item in optimized["assumptions"]] or ["- none"])
    lines += ["", "## Blocking question", "", optimized["blocking_questions"][0] if optimized["blocking_questions"] else "None.", ""]
    lines += ["## Context to index as artifacts", ""]
    for item in packet["envelope"]["artifacts"]:
        lines.append("- `%s` %s (sha256 `%s`): %s" % (item["id"], item["path"], item["sha256"][:12], item["purpose"]))
    lines += ["", "## Original request", "", "> " + packet["raw_request"]["text"].replace("\n", "\n> "), ""]
    return "\n".join(lines)


def _pack_note(artifacts: Sequence[Dict[str, Any]]) -> Optional[str]:
    for item in artifacts:
        if item["id"] == "KB-PACK":
            twin = item["path"][:-len(".md")] + ".json" if item["path"].endswith(".md") else None
            return "Copy only the facts you rely on from the pack (`envelope.facts` of %s), citing source_ref KB-PACK and the given locator." % (
                "`%s`" % twin if twin else "its JSON")
    return None


def render_promptizer_prompt(
    slug: str, number: int, optimized: Dict[str, Any], artifacts: Sequence[Dict[str, Any]], md_rel: str, md_sha: str,
    brief_revision: int, verification: Sequence[Dict[str, Any]], seed: Optional[Dict[str, Any]],
) -> str:
    if seed is not None:
        head = re.sub(r"brief\.r\d+\.json", "brief.r%d.json" % brief_revision, seed["promptizer_handoff"], count=1)
        lines = [head, "", "Optimized request: %s (sha256 %s). Index the items listed in its `Context to index` section too." % (md_rel, md_sha)]
        note = _pack_note(artifacts)
        if note:
            lines.append(note)
        return "\n".join(lines)
    scope = optimized["scope"]
    lines = [
        "You are the Promptizer for task %s. Classify the request, gather only the minimum relevant context and write the task brief to "
        "WORKFLOW_HANDOFFS/%s/brief.r%d.json (schema 2.0; start from `wf new brief %s`; replace every <FILL...> placeholder). "
        "Do not write the implementation prompt, the plan or code." % (slug, slug, brief_revision, slug),
        "",
        "Read the optimized request first: %s (sha256 %s)." % (md_rel, md_sha),
        "- Objective: %s" % optimized["objective"],
        "- Task class hint: %s (confirm or correct it)" % optimized["task_class_hint"],
        "- Allowed paths: %s" % (", ".join(scope["allowed_paths"]) or "decide from the request"),
        "- Exclusions: %s" % ("; ".join(scope["exclusions"]) or "none stated"),
        "- Constraints (request and Memory Bank): %s" % ("; ".join(scope["constraints"]) or "none recorded"),
        "- Acceptance hints: %s" % ("; ".join("%s -> %s" % (item["verification"]["instruction"], item["verification"]["expected_result"]) for item in optimized["acceptance_hints"]) or "none"),
        "- Non-goals: %s" % ("; ".join(optimized["non_goals"]) or "none stated"),
    ]
    if optimized["assumptions"]:
        lines.append("- Assumptions to confirm: %s" % "; ".join("[ASSUMPTION] " + item for item in optimized["assumptions"]))
    if optimized["blocking_questions"]:
        lines.append("- Ask the user this one blocking question before writing the brief: %s" % optimized["blocking_questions"][0])
    lines += ["", "Index these as artifacts exactly as given (they carry real digests): %s." % ", ".join("%s = %s" % (item["id"], item["path"]) for item in artifacts)]
    note = _pack_note(artifacts)
    if note:
        lines.append(note)
    if verification:
        lines.append("Project verification commands from the Memory Bank (use them for checks where they fit): %s" % "; ".join("%s -> %s" % (item["command"], item["expected_result"]) for item in verification))
    return "\n".join(lines)


def build_request(
    root: Path, slug: str, *, optimized: Dict[str, Any], author: str, kb_dir: str = DEFAULT_KB_DIR,
    from_seed: Optional[str] = None, force: bool = False,
) -> Tuple[int, List[Path], Dict[str, Any]]:
    """Write ``request.r<N>.md`` and ``.json`` (create-only) after the quality checks of the prompt optimizer."""
    root = Path(root).resolve()
    context = loop_context(read_events(root, slug))
    if context["opened"] is None:
        raise WfxError("the loop of %s is not open: run `%s orch init %s --request ...`" % (slug, WFX, slug))
    iteration = context["iteration"]
    raw = context["opened"]["data"]["request"]
    opt: Dict[str, Any] = {
        "objective": "", "task_class_hint": "unspecified", "change": None,
        "scope": {"allowed_paths": [], "exclusions": [], "constraints": []}, "acceptance_hints": [], "non_goals": [],
        "assumptions": [], "blocking_questions": [],
    }
    for key, value in optimized.items():
        if key == "scope":
            opt["scope"].update(value)
        else:
            opt[key] = value
    seed: Optional[Dict[str, Any]] = None
    seed_artifacts: List[Dict[str, Any]] = []
    seed_facts: List[Dict[str, Any]] = []
    if from_seed:
        seed_rel = clean_rel(from_seed, "--from-seed")
        seed_path = root / seed_rel
        if not seed_path.is_file():
            raise WfxError("change seed not found: %s" % seed_rel)
        seed = load_object(seed_path)
        require_valid(seed, "change-seed", seed_rel)
        opt["change"] = {
            "kind": seed["change"]["kind"], "trigger": seed["change"]["trigger"],
            "baseline_plan": {"path": seed["baseline_plan"]["path"], "revision": seed["baseline_plan"]["revision"]},
            "seed": {"path": seed_rel, "sha256": sha256_file(seed_path)},
        }
        if not opt["objective"]:
            opt["objective"] = first_sentence("Change delivered work: %s" % seed["change"]["observed"], 300)
        if not opt["scope"]["allowed_paths"]:
            opt["scope"]["allowed_paths"] = _unique(list(seed["affected_paths"]) + [task_rel(slug)])
        opt["scope"]["constraints"] = _unique(list(opt["scope"]["constraints"]) + list(seed["constraints"]))
        opt["scope"]["exclusions"] = _unique(list(opt["scope"]["exclusions"]) + list(seed["out_of_scope"]))
        if not opt["acceptance_hints"]:
            opt["acceptance_hints"] = [{"id": item["id"], "condition": item["condition"], "verification": item["verification"]}
                                       for item in seed["candidate_criteria"]["change"] + seed["candidate_criteria"]["regression"]]
        if opt["task_class_hint"] == "unspecified":
            opt["task_class_hint"] = "small_change"
        seed_artifacts, seed_facts = list(seed["envelope"]["artifacts"]), list(seed["envelope"]["facts"])
        seed_artifacts.insert(0, {"id": "SD-SEED", "path": seed_rel, "purpose": "Change seed this change was derived from", "sha256": sha256_file(seed_path)})
    if not opt["objective"]:
        opt["objective"] = first_sentence(raw["text"], 300)
    for position, hint in enumerate(opt["acceptance_hints"], 1):
        hint.setdefault("id", "H%d" % position)

    pack_found = mb.latest_pack(root, slug)
    pack = load_object(pack_found[1]) if pack_found else None
    has_pack = bool(pack and pack["created_at"] >= context["start_at"])
    frozen: List[str] = list(pack["envelope"]["frozen_paths"]) if has_pack and pack else []
    verification = list(pack["envelope"]["verification"]) if has_pack and pack else []
    if has_pack and pack:
        opt["scope"]["constraints"] = _unique(list(opt["scope"]["constraints"]) + list(pack["envelope"]["constraints"]))
        opt["scope"]["exclusions"] = _unique(list(opt["scope"]["exclusions"]) + list(pack["envelope"]["exclusions"]))
    base_artifacts = list(seed_artifacts)
    if has_pack and pack:
        # The pack of this iteration is the context of the change; the one of the delivered iteration stays as history.
        fresh = list(pack["envelope"]["artifacts"])
        fresh_paths = {item["path"] for item in fresh}
        carried: List[Dict[str, Any]] = []
        for item in base_artifacts:
            if item["id"] == "KB-PACK":
                if item["path"] in fresh_paths:
                    continue
                item = dict(item, id="SD-KB-PACK", purpose="Memory Bank context of the delivered iteration (frozen)")
            carried.append(item)
        base_artifacts = carried + fresh
    brief_revision = _next_brief_revision(task_dir(root, slug))
    kb_present = (root / kb_dir).is_dir()
    directory = orch_dir(root, slug)

    def builder(number: int) -> Dict[str, str]:
        md_rel = task_rel(slug, ORCHESTRATION_SUBDIR, "request.r%d.md" % number)
        draft = {
            "kind": "request-packet", "version": "1.0", "task_id": slug, "revision": number, "iteration": iteration,
            "created_at": utc_now(), "author": author, "raw_request": raw, "optimized": opt,
            "envelope": {"artifacts": base_artifacts, "facts": seed_facts}, "quality": {"passed": False, "checks": []}, "promptizer_prompt": "x" * 40,
        }
        md_text = render_request_md(draft, number)
        md_sha = sha256_bytes(md_text.replace("\r\n", "\n").encode("utf-8"))
        artifacts = [{"id": "REQ", "path": md_rel, "purpose": "Optimized request for the Promptizer (r%d, iteration %d)" % (number, iteration), "sha256": md_sha}] + base_artifacts
        draft["envelope"]["artifacts"] = artifacts
        md_text = render_request_md(draft, number)
        md_sha = sha256_bytes(md_text.replace("\r\n", "\n").encode("utf-8"))
        artifacts[0]["sha256"] = md_sha
        prompt = render_promptizer_prompt(slug, number, opt, artifacts, md_rel, md_sha, brief_revision, verification, seed)
        checks = quality_checks(opt, raw["text"], frozen, has_pack, kb_present, prompt, root)
        passed = all(item["passed"] for item in checks)
        if not passed and not force:
            raise WfxError("the optimized request fails %d quality check(s):\n%s" % (
                sum(1 for item in checks if not item["passed"]),
                "\n".join("  - %s: %s" % (item["id"], item["detail"]) for item in checks if not item["passed"])))
        draft.update({"quality": {"passed": passed, "checks": checks}, "promptizer_prompt": prompt})
        require_valid(draft, "request-packet", "the optimized request")
        return {".md": md_text, ".json": json_text(draft)}

    number, created = create_set(directory, "request", builder)
    json_file = [path for path in created if path.suffix == ".json"][0]
    return number, created, load_object(json_file)


def latest_request(root: Path, slug: str, iteration: Optional[int] = None) -> Optional[Tuple[int, Path, Dict[str, Any]]]:
    best: Optional[Tuple[int, Path, Dict[str, Any]]] = None
    for entry in sorted(orch_dir(root, slug).glob("request.r*.json")):
        match = re.match(r"^request\.r(\d+)\.json$", entry.name)
        if not match:
            continue
        document = load_object(entry)
        if iteration is not None and document.get("iteration") != iteration:
            continue
        if best is None or int(match.group(1)) > best[0]:
            best = (int(match.group(1)), entry, document)
    return best


# --------------------------------------------------------------------------- the workflow chain

def _scan(directory: Path) -> Dict[str, Any]:
    briefs: List[int] = []
    prompts: List[int] = []
    plans: Dict[int, bool] = {}
    if directory.is_dir():
        for entry in directory.iterdir():
            match = ARTIFACT_RE.match(entry.name)
            if match:
                (briefs if match.group(1) == "brief" else prompts).append(int(match.group(2)))
            plan = PLAN_RE.match(entry.name)
            if plan:
                plans[int(plan.group(1))] = plans.get(int(plan.group(1)), False) or bool(plan.group(2))
    return {"briefs": briefs, "prompts": prompts, "plans": plans}


def _chain(directory: Path, root: Path, plan_revision: int, approved: bool) -> Tuple[int, int]:
    """``(prompt revision, brief revision)`` the latest plan was derived from (0 when unknown)."""
    plan_path = directory / ("plan.r%d.approved.json" % plan_revision if approved else "plan.r%d.json" % plan_revision)
    prompt_rev = brief_rev = 0
    try:
        plan = load_object(plan_path)
        predecessor = plan.get("predecessor") or {}
        match = re.search(r"prompt\.r(\d+)\.json$", predecessor.get("path", ""))
        prompt_rev = int(match.group(1)) if match else int(predecessor.get("revision") or 0)
        prompt_path = root / predecessor["path"] if predecessor.get("path") else None
        if prompt_path and prompt_path.is_file():
            parent = (load_object(prompt_path).get("predecessor") or {})
            match = re.search(r"brief\.r(\d+)\.json$", parent.get("path", ""))
            brief_rev = int(match.group(1)) if match else int(parent.get("revision") or 0)
    except (WfxError, KeyError, TypeError):
        pass
    return prompt_rev, brief_rev


def workflow_stage(root: Path, slug: str, wf: Optional[Path], context: Dict[str, Any]) -> Dict[str, Any]:
    """Where the agent-workflow chain of the current iteration stands. ``delivered`` is True when it is evaluable."""
    directory = task_dir(root, slug)
    scan = _scan(directory)
    status: Optional[Dict[str, Any]] = None
    if wf is not None and directory.is_dir():
        try:
            status = wfbridge.wf_status(root, wf, slug)
        except WfxError:
            status = None
    result: Dict[str, Any] = {"stage": "brief-needed", "delivered": False, "wf_phase": (status or {}).get("phase"), "detail": None}
    plans = scan["plans"]
    if not plans:
        if scan["prompts"]:
            result["stage"] = "plan-needed"
        elif scan["briefs"]:
            result["stage"] = "prompt-needed"
        else:
            result["stage"] = "brief-needed"
        return result
    latest = max(plans)
    approved_revs = [number for number, flag in plans.items() if flag]
    chain_prompt, chain_brief = _chain(directory, root, latest, plans[latest])
    if chain_prompt and scan["prompts"] and max(scan["prompts"]) > chain_prompt:
        result["stage"] = "change-plan-needed"
        return result
    if chain_brief and scan["briefs"] and max(scan["briefs"]) > chain_brief:
        result["stage"] = "change-prompt-needed"
        return result
    newest_approved = max(approved_revs, default=0)
    if context["iteration"] >= 2 and latest <= context["baseline_plan_revision"] and newest_approved <= context["baseline_plan_revision"]:
        result["stage"] = "change-brief-needed"
        return result
    phase = (status or {}).get("phase")
    if status is None:
        reports = reflect._fallback_steps(root, directory, load_object(directory / ("plan.r%d.approved.json" % newest_approved)), "WORKFLOW_HANDOFFS/%s/plan.r%d.approved.json" % (slug, newest_approved)) if newest_approved else {}
        phase = "done" if reports and all(item["state"] == "PASS" for item in reports.values()) and newest_approved == latest else "executing" if newest_approved else "plan-draft"
        result["detail"] = "wf was not found: the stage is derived from the files"
    if phase == "plan-draft":
        result["stage"] = "plan-review"
    elif phase in ("approved", "executing"):
        result["stage"] = "execute"
    elif phase == "done":
        records = (status or {}).get("change", {}).get("records", []) if status else []
        latest_record = records[-1] if records else None
        if latest_record and latest_record.get("certificate") is None:
            result["stage"] = "certify"
        elif latest_record and latest_record.get("verdict") == "NOT_CERTIFIED":
            result["stage"] = "certificate-failed"
        elif latest_record and latest_record.get("verdict") == "CERTIFIED_WITH_RESERVATIONS" and not context["reservations"]:
            result["stage"] = "reservations"
        else:
            result["stage"], result["delivered"] = "delivered", True
    else:
        result["stage"] = "brief-needed"
    return result


# --------------------------------------------------------------------------- derived state

def _kb_exists(root: Path, kb_dir: str) -> bool:
    return (Path(root) / kb_dir).is_dir()


def derive_state(root: Path, slug: str, wf: Optional[Path], kb_dir: str = DEFAULT_KB_DIR, max_iterations: int = reflect.DEFAULT_MAX_ITERATIONS) -> Dict[str, Any]:
    root = Path(root).resolve()
    require_slug(slug)
    events = read_events(root, slug)
    context = loop_context(events)
    state: Dict[str, Any] = {
        "task_id": slug, "phase": "not-started", "stage": None, "iteration": context["iteration"], "gate": None, "warnings": [],
        "artifacts": {}, "workflow": None, "proposals": [],
    }
    if context["opened"] is None:
        return state
    if context["closed"] is not None:
        state.update(phase="closed", stage=context["closed"]["data"]["outcome"])
        return state
    start_at = context["start_at"]
    pack_found = mb.latest_pack(root, slug)
    pack = load_object(pack_found[1]) if pack_found else None
    pack_fresh = bool(pack and pack["created_at"] >= start_at)
    request = latest_request(root, slug, context["iteration"])
    state["artifacts"] = {
        "pack": rel_posix(pack_found[1], root) if pack_found else None, "request": rel_posix(request[1], root) if request else None,
    }
    if _kb_exists(root, kb_dir) and not pack_fresh:
        state["phase"] = "context"
        return state
    if request is None:
        state["phase"] = "optimize"
        return state
    drift_warnings: List[str] = []
    if pack_fresh:
        try:
            drift = mb.drift(root, slug)
            if drift["status"] == "stale":
                drift_warnings.append("the Memory Bank changed after the pack was frozen (%s); ask for a new pack revision" % ", ".join(drift["changed"] + drift["added"] + drift["missing"]))
        except WfxError as error:
            drift_warnings.append(str(error))

    def settle(phase: str, stage: Optional[str]) -> Dict[str, Any]:
        state.update(phase=phase, stage=stage)
        if phase in ("workflow", "evaluate", "decide"):  # once a decision exists the pack is no longer consumed
            state["warnings"].extend(drift_warnings)
        return state

    flow = workflow_stage(root, slug, wf, context)
    state["workflow"] = flow
    if not flow["delivered"]:
        return settle("workflow", flow["stage"])
    dossier = reflect.latest_dossier(root, slug)
    current = reflect.assemble_dossier(root, slug, wf, validate=False)
    if dossier is None or dossier[2]["created_at"] < start_at or dossier[2]["source_digest"] != current["source_digest"]:
        return settle("evaluate", "dossier")
    dossier_sha = sha256_file(dossier[1])
    reviews = [item for item in reflect.list_reviews(root, slug) if item["doc"].get("dossier", {}).get("sha256") == dossier_sha]
    state["artifacts"].update(dossier=rel_posix(dossier[1], root), reviews=[item["path"] for item in reviews])
    if not reviews:
        return settle("evaluate", "review")
    gate = reflect.gate(root, slug, wf, max_iterations, current=current)
    state["gate"] = gate
    if gate["recommendation"] == "RE-REVIEW":
        return settle("evaluate", "review")
    decision = context["decision"]
    if decision is None:
        return settle("decide", gate["recommendation"])
    outcome = decision["data"]["outcome"]
    seed = latest_file(reflect.reflection_dir(root, slug), "change-seed")
    seed_fresh = False
    if seed is not None:
        seed_doc = load_object(seed[1])
        seed_fresh = all(item["sha256"] == sha256_file(root / item["path"]) for item in seed_doc["from_review"] if (root / item["path"]).is_file()) and seed_doc["created_at"] >= decision["at"]
        state["artifacts"]["seed"] = rel_posix(seed[1], root) if seed_fresh else None
    if outcome == "iterate":
        state.update(phase="next-iteration" if seed_fresh else "improve", stage=outcome)
        return state
    if outcome == "accept":
        learnings = [entry for item in reviews for entry in item["doc"]["kb_learnings"]]
        proposals = mb_ops.proposal_states(root, slug)
        state["proposals"] = proposals
        resolved = bool(context["kb_updates"]) or not _kb_exists(root, kb_dir)
        if learnings and not resolved and (not proposals or any(item["state"] != "applied" for item in proposals)):
            state.update(phase="memory-update", stage="propose" if not proposals else "approve" if any(item["state"] == "pending" for item in proposals) else "apply")
            return state
    state.update(phase="close", stage=outcome)
    return state


# --------------------------------------------------------------------------- next action

def _action(worker: str, summary: str, prompt: Optional[str] = None, commands: Sequence[str] = (), artifacts: Sequence[str] = ()) -> Dict[str, Any]:
    return {"worker": worker, "summary": summary, "prompt": prompt, "commands": list(commands), "artifacts": list(artifacts)}


def _artifact_line(rel: str, document: Dict[str, Any]) -> str:
    return "Artifact: %s | task_id=%s | handoff_id=%s | revision=%s" % (rel, document.get("task_id"), document.get("handoff_id"), document.get("revision"))


def _latest_json(directory: Path, kind: str) -> Optional[Tuple[int, Path]]:
    best: Optional[Tuple[int, Path]] = None
    if directory.is_dir():
        for entry in directory.iterdir():
            match = re.match(r"^%s\.r(\d+)\.json$" % kind, entry.name)
            if match and (best is None or int(match.group(1)) > best[0]):
                best = (int(match.group(1)), entry)
    return best


def next_action(root: Path, slug: str, wf: Optional[Path], kb_dir: str = DEFAULT_KB_DIR, max_iterations: int = reflect.DEFAULT_MAX_ITERATIONS) -> Dict[str, Any]:
    root = Path(root).resolve()
    state = derive_state(root, slug, wf, kb_dir, max_iterations)
    phase, stage = state["phase"], state["stage"]
    context = loop_context(read_events(root, slug))
    directory = task_dir(root, slug)
    if phase == "not-started":
        action = _action("HUMAN", "Open the loop with the raw request.", commands=['%s orch init %s --request "<your request>"' % (WFX, slug)])
    elif phase == "closed":
        action = _action("none", "The loop is closed (%s)." % stage)
    elif phase == "context":
        raw = context["opened"]["data"]["request"]["text"]
        query = first_sentence(raw, 160).replace('"', "'")
        action = _action(
            "Memory Keeper", "Freeze the Memory Bank context for this task.",
            prompt="Task %s: build the frozen Memory Bank context pack with the command below, read its warnings (unfilled entries, placeholders) and hand the pack back to the Orchestrator. Do not edit memory-bank/." % slug,
            commands=['%s mb pack %s --query "%s"' % (WFX, slug, query)])
    elif phase == "optimize":
        raw = context["opened"]["data"]["request"]["text"]
        seed = latest_file(reflect.reflection_dir(root, slug), "change-seed")
        if context["iteration"] >= 2 and seed is not None:
            command = "%s orch optimize %s --from-seed %s" % (WFX, slug, rel_posix(seed[1], root))
        else:
            command = '%s orch optimize %s --objective "<one sentence>" --allow <path> --accept "<check command> => exit code 0"' % (WFX, slug)
        action = _action(
            "Orchestrator", "Turn the raw request into the optimized request packet (prompt optimizer).",
            prompt="Task %s: optimize this request for the Promptizer following skills/orchestrator/references/prompt-optimizer.md. Raw request: %s" % (slug, raw),
            commands=[command])
    elif phase == "workflow":
        action = _workflow_action(root, slug, wf, stage, state, context, directory)
    elif phase == "evaluate" and stage == "dossier":
        action = _action(
            "Evaluator", "The delivery is complete: build the review dossier.",
            prompt="Task %s is delivered. Build the dossier with the command below, then review it following skills/reflection-loop/SKILL.md." % slug,
            commands=["%s reflect dossier %s" % (WFX, slug)])
    elif phase == "evaluate":
        dossier = state["artifacts"].get("dossier")
        reasons = "; ".join((state.get("gate") or {}).get("reasons", []))
        action = _action(
            "Evaluator", "Review the dossier and write the review." + (" (%s)" % reasons if reasons else ""),
            prompt="Task %s: read %s and its Markdown twin, follow skills/reflection-loop/SKILL.md and skills/reflection-loop/references/rubric.md, then write "
                   "WORKFLOW_HANDOFFS/%s/reflection/review.r<N>.json from skills/reflection-loop/templates/review.template.json (iteration %d). "
                   "Validate it with `%s validate <review>`. Do not modify project files." % (slug, dossier, slug, state["iteration"], WFX),
            commands=["%s validate WORKFLOW_HANDOFFS/%s/reflection/review.r<N>.json" % (WFX, slug)], artifacts=[dossier] if dossier else [])
    elif phase == "decide":
        gate = state["gate"]
        action = _action(
            "HUMAN", "Gate recommendation: %s (%s). Decide the outcome of iteration %d." % (gate["recommendation"], "; ".join(gate["reasons"]), state["iteration"]),
            commands=[
                '%s orch decide %s accept --reason "<why>"%s' % (WFX, slug, " --accept-reservations" if gate["recommendation"] == "ACCEPT_WITH_RESERVATIONS" else ""),
                '%s orch decide %s iterate --reason "<why>"' % (WFX, slug),
                '%s orch decide %s escalate --reason "<why>"' % (WFX, slug),
                '%s orch decide %s stop --reason "<why>"' % (WFX, slug)],
            artifacts=gate["reviews"])
    elif phase == "improve":
        action = _action(
            "Optimizer", "Turn the open findings into a change seed for the agent-workflow change path.",
            prompt="Task %s: follow skills/reflection-loop/SKILL.md (Optimizer): generate the seed, read it, and hand its paste-ready text to the Orchestrator. Do not edit project files." % slug,
            commands=["%s reflect seed %s" % (WFX, slug)])
    elif phase == "next-iteration":
        action = _action(
            "HUMAN", "Start iteration %d from the change seed." % (state["iteration"] + 1),
            commands=["%s orch iterate %s" % (WFX, slug)], artifacts=[state["artifacts"].get("seed") or ""])
    elif phase == "memory-update":
        action = _memory_action(slug, stage, state)
    else:
        action = _action(
            "HUMAN", "Close the loop.",
            commands=['%s orch close %s --outcome %s --reason "<why>"' % (WFX, slug, {"accept": "accepted", "escalate": "escalated"}.get(stage or "", "stopped"))])
    action.update(phase=phase, stage=stage, iteration=state["iteration"], warnings=state["warnings"])
    return action


def _memory_action(slug: str, stage: Optional[str], state: Dict[str, Any]) -> Dict[str, Any]:
    if stage == "propose":
        return _action("Memory Keeper", "Turn the review learnings into a Memory Bank proposal.",
                       prompt="Task %s: create the proposal with the command below and show its operations to the human. Do not edit memory-bank/." % slug,
                       commands=["%s reflect learn %s" % (WFX, slug)])
    pending = [item for item in state["proposals"] if item["state"] == "pending"]
    if stage == "approve" and pending:
        return _action("HUMAN", "Review and approve the Memory Bank proposal (human only).",
                       commands=["%s mb approve %s --statement \"<your statement>\"" % (WFX, pending[0]["path"])], artifacts=[pending[0]["path"]])
    approved = [item for item in state["proposals"] if item["state"] == "approved"]
    path = approved[0]["path"] if approved else "<proposal>"
    return _action("Memory Keeper", "Apply the approved proposal.",
                   prompt="Task %s: dry-run the approved proposal, show the diff to the human, then apply it." % slug,
                   commands=["%s mb apply %s" % (WFX, path), "%s mb apply %s --apply" % (WFX, path)], artifacts=[path])


def _workflow_action(root: Path, slug: str, wf: Optional[Path], stage: Optional[str], state: Dict[str, Any], context: Dict[str, Any], directory: Path) -> Dict[str, Any]:
    request = latest_request(root, slug, context["iteration"])
    request_rel = rel_posix(request[1], root) if request else None
    if stage in ("brief-needed", "change-brief-needed"):
        return _action("Promptizer", "The Promptizer writes the %s brief from the optimized request." % ("change" if stage.startswith("change") else "task"),
                       prompt=request[2]["promptizer_prompt"] if request else None,
                       commands=["wf new brief %s --objective \"<one sentence>\" --allow <path>" % slug], artifacts=[request_rel] if request_rel else [])
    if stage == "prompt-needed" or stage == "change-prompt-needed":
        brief = _latest_json(directory, "brief")
        document = load_object(brief[1]) if brief else {}
        rel = rel_posix(brief[1], root) if brief else "<brief>"
        text = ("Read skills/agent-workflow/SKILL.md, skills/prompter/SKILL.md%s and the exact brief JSON named below. Draft one self-contained implementation prompt and a "
                "prompt-stage JSON envelope%s. Do not plan or implement.") % (
            ", skills/change-assurance/SKILL.md" if stage.startswith("change") else "",
            " with change criteria CRn, non-regression criteria REGn and a DONE WHEN that requires the certificate verdict" if stage.startswith("change") else "")
        return _action("Prompter", "The Prompter turns the reviewed brief into the implementation prompt.", prompt="%s\n\n%s" % (text, _artifact_line(rel, document)),
                       commands=["wf new prompt %s" % slug], artifacts=[rel])
    if stage in ("plan-needed", "change-plan-needed"):
        prompt = _latest_json(directory, "prompt")
        document = load_object(prompt[1]) if prompt else {}
        rel = rel_posix(prompt[1], root) if prompt else "<prompt>"
        text = ("Read skills/agent-workflow/SKILL.md, skills/agent-workflow/references/envelope.md%s and the exact prompt JSON named below. Produce a plan-stage JSON envelope%s. "
                "Never approve it: the human runs `wf approve`.") % (
            ", skills/change-assurance/SKILL.md" if stage.startswith("change") else "",
            " as a new plan revision plus change/change-record.r<N>.json (impact, insertion policy, baseline, post, certify)" if stage.startswith("change") else "")
        return _action("Planner", "The Planner turns the reviewed prompt into the smallest verifiable plan.", prompt="%s\n\n%s" % (text, _artifact_line(rel, document)),
                       commands=["wf new plan %s" % slug], artifacts=[rel])
    if stage == "reservations":
        return _action("HUMAN", "The change certificate carries reservations: review every waiver, known failure and removal.",
                       commands=['%s orch accept-reservations %s --reason "<what you accepted>"' % (WFX, slug)])
    if wf is None:
        return _action("HUMAN", "wf.py was not found: run `wf next %s` yourself." % slug)
    nxt = wfbridge.wf_next(root, wf, slug)
    return _action(nxt.get("role") or "HUMAN", nxt.get("summary") or "", prompt=nxt.get("prompt"), commands=nxt.get("commands") or [],
                   artifacts=[item for item in [nxt.get("artifact")] if item])


# --------------------------------------------------------------------------- human decisions

def decide(root: Path, slug: str, wf: Optional[Path], outcome: str, reason: str, *, accept_reservations: bool = False, override: bool = False,
           actor: Optional[str] = None, kb_dir: str = DEFAULT_KB_DIR) -> Dict[str, Any]:
    if outcome not in OUTCOMES:
        raise WfxError("outcome must be one of %s" % ", ".join(OUTCOMES))
    if len(reason.strip()) < 3:
        raise WfxError("a reason is required (--reason)")
    state = derive_state(root, slug, wf, kb_dir)
    if state["phase"] != "decide":
        raise WfxError("nothing to decide now: the loop is in phase %r (stage %s). Run `%s orch next %s`" % (state["phase"], state["stage"], WFX, slug))
    gate = state["gate"]
    recommendation = gate["recommendation"]
    allowed = {"accept": ("ACCEPT", "ACCEPT_WITH_RESERVATIONS"), "iterate": ("ITERATE",)}.get(outcome)
    if allowed is not None and recommendation not in allowed and not override:
        raise WfxError("the gate recommends %s, which does not support %r; pass --override to decide otherwise (it is recorded)" % (recommendation, outcome))
    if outcome == "accept" and recommendation == "ACCEPT_WITH_RESERVATIONS" and not accept_reservations:
        raise WfxError("the review has reservations: pass --accept-reservations to accept them explicitly")
    data: Dict[str, Any] = {"outcome": outcome, "reason": reason.strip(), "iteration": state["iteration"], "gate": recommendation}
    if override:
        data["override"] = True
    if gate.get("reviews"):
        data["reviews"] = gate["reviews"]
    event = append_event(root, slug, "decision", data, actor)
    if outcome == "accept" and recommendation == "ACCEPT_WITH_RESERVATIONS":
        append_event(root, slug, "reservations-accepted", {"scope": "review", "reason": reason.strip()}, actor)
    return event


def start_iteration(root: Path, slug: str, wf: Optional[Path], actor: Optional[str] = None, kb_dir: str = DEFAULT_KB_DIR) -> Dict[str, Any]:
    state = derive_state(root, slug, wf, kb_dir)
    if state["phase"] != "next-iteration":
        raise WfxError("cannot start a new iteration now: the loop is in phase %r" % state["phase"])
    seed_rel = state["artifacts"]["seed"]
    approved = reflect.latest_approved_plan(task_dir(root, slug))
    return append_event(root, slug, "iteration-started", {
        "iteration": state["iteration"] + 1, "seed": {"path": seed_rel, "sha256": sha256_file(Path(root) / seed_rel)},
        "baseline_plan_revision": approved[0] if approved else 0}, actor)


def close_loop(root: Path, slug: str, wf: Optional[Path], outcome: str, reason: str, actor: Optional[str] = None, kb_dir: str = DEFAULT_KB_DIR, skip_memory: bool = False) -> Dict[str, Any]:
    if outcome not in ("accepted", "stopped", "escalated"):
        raise WfxError("outcome must be accepted, stopped or escalated")
    if len(reason.strip()) < 3:
        raise WfxError("a reason is required (--reason)")
    state = derive_state(root, slug, wf, kb_dir)
    if state["phase"] == "closed":
        raise WfxError("the loop is already closed")
    if state["phase"] == "not-started":
        raise WfxError("the loop was never opened")
    if outcome == "accepted" and state["phase"] != "close":
        if not (skip_memory and state["phase"] == "memory-update"):
            raise WfxError("cannot close as accepted from phase %r: decide `accept` first and finish the Memory Bank update (or pass --skip-memory)" % state["phase"])
        append_event(root, slug, "kb-update", {"outcome": "deferred", "reason": "closed with --skip-memory"}, actor)
    return append_event(root, slug, "loop-closed", {"outcome": outcome, "reason": reason.strip()}, actor)


def accept_reservations(root: Path, slug: str, reason: str, actor: Optional[str] = None) -> Dict[str, Any]:
    if len(reason.strip()) < 3:
        raise WfxError("a reason is required (--reason)")
    return append_event(root, slug, "reservations-accepted", {"scope": "change-certificate", "reason": reason.strip()}, actor)


def record_kb_update(root: Path, slug: str, outcome: str, reason: str, actor: Optional[str] = None) -> Dict[str, Any]:
    if outcome not in ("applied", "rejected", "deferred"):
        raise WfxError("outcome must be applied, rejected or deferred")
    return append_event(root, slug, "kb-update", {"outcome": outcome, "reason": reason}, actor)
