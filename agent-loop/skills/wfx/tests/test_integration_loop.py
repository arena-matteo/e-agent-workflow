import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import wf_fixture as fx  # noqa: E402
import wfx as wfxmain  # noqa: E402
from wfxlib import common, mb_ops, orch, wfbridge  # noqa: E402

TEMPLATE = fx.template_root()


def tree_digest(folder):
    digest = hashlib.sha256()
    count = 0
    for path in sorted(Path(folder).rglob("*")):
        rel = path.relative_to(folder).as_posix()
        if path.is_dir():
            if path.name == "__pycache__":
                digest.update(("PYCACHE:" + rel).encode())
            continue
        digest.update(rel.encode() + b"\0" + path.read_bytes())
        count += 1
    return digest.hexdigest(), count


TEMPLATE_BEFORE = {}


def setUpModule():
    if TEMPLATE is not None:
        TEMPLATE_BEFORE["digest"] = tree_digest(TEMPLATE)


def tearDownModule():
    if TEMPLATE is not None:
        assert tree_digest(TEMPLATE) == TEMPLATE_BEFORE["digest"], "the agent-workflow template tree was modified by the tests"


SAFETY = """---
id: safety
title: Safety and preservation
kind: safety
summary: Rules for every change.
tags: [safety]
updated: %(d)s
---
# Safety

## Constraints

- [SAFE-1] Standard library only.

## Frozen paths

- `src/core.py`
"""

VERIFICATION = """---
id: verification
title: Verification
kind: verification
summary: Checks.
tags: [verification]
updated: %(d)s
---
# Verification

## Regression suite

- [VER-1] Unit tests: `python -m unittest discover -s tests` -> exit code 0
"""

ARCHITECTURE = """---
id: architecture
title: Architecture
kind: core
summary: Modules.
tags: [architecture]
paths: [src/]
updated: %(d)s
---
# Architecture

## Modules

- [ARCH-1] The exporter lives in src/exporter.py and has no third-party imports.
"""


@fx.requires_wf
class FullLoopTests(unittest.TestCase):
    """The whole loop (Memory Bank -> agent-workflow -> Evaluator/Optimizer, orchestrated) against the real wf 2.x."""

    project = None
    phases = None
    maxDiff = None

    @classmethod
    def cli(cls, *args, expect=0):
        out, err = io.StringIO(), io.StringIO()
        argv = list(args) if "--root" in args else list(args) + ["--root", str(cls.project.root)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wfxmain.main(argv)
        if expect is not None and code != expect:
            raise AssertionError("wfx %s -> %d\n%s\n%s" % (" ".join(args), code, out.getvalue(), err.getvalue()))
        return out.getvalue()

    @classmethod
    def next(cls, slug="demo"):
        data = json.loads(cls.cli("orch", "next", slug, "--json"))
        cls.phases.append((data["phase"], data["stage"], data["worker"]))
        return data

    @classmethod
    def setUpClass(cls):
        cls.phases = []
        cls.project = p = fx.Project()
        cls.addClassCleanup(p.cleanup)  # also runs when this method fails half way
        p.seed_project()
        today = common.today()
        cls.cli("mb", "init", "--project-name", "Demo")
        p.write("memory-bank/safety.md", SAFETY % {"d": today})
        p.write("memory-bank/verification.md", VERIFICATION % {"d": today})
        p.write("memory-bank/architecture.md", ARCHITECTURE % {"d": today})
        cls.cli("mb", "index", "--apply")
        cls.cli("mb", "context", "--apply")
        cls.cli("orch", "init", "demo", "--request", "Add a CSV export function with a unit test to the demo exporter")
        cls.next()
        cls.cli("orch", "optimize", "demo", "--objective", "Add a to_csv function to src/exporter.py with a unit test", "--allow", "src", "--allow", "tests",
                "--accept", fx.PY_CHECK_1 + " => exit code 0", "--accept", fx.PY_CHECK_2 + " => exit code 0", "--task-class", "small_change")
        cls.next()
        request = orch.latest_request(p.root, "demo")
        pack = common.load_object(p.root / "WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.json")
        # The roles of agent-workflow author the brief, prompt and plan from the fragments they were given.
        brief = p.author_brief("demo", extra_artifacts=request[2]["envelope"]["artifacts"], extra_facts=pack["envelope"]["facts"][:2],
                               constraints=request[2]["optimized"]["scope"]["constraints"])
        cls.next()
        prompt = p.author_prompt("demo", brief)
        cls.next()
        plan = p.author_plan("demo", prompt, [p.step("step-1", "Create src/exporter.py with to_csv", ["src/exporter.py"], "AC1"),
                                              p.step("step-2", "Create tests/test_exporter.py", ["tests/test_exporter.py"], "AC2", ["step-1"])])
        cls.next()
        approved = p.approve(plan)
        cls.next()
        p.run_step("demo", approved, "step-1", {"src/exporter.py": fx.EXPORTER_SRC}, ["AC1"])
        p.run_step("demo", approved, "step-2", {"tests/test_exporter.py": fx.EXPORTER_TEST}, ["AC2"])
        cls.next()
        cls.cli("reflect", "dossier", "demo")
        cls.next()
        dossier = p.load("WORKFLOW_HANDOFFS/demo/reflection/dossier.r1.json")
        d_rel = "WORKFLOW_HANDOFFS/demo/reflection/dossier.r1.json"
        review = {
            "kind": "review", "version": "1.0", "review_id": "demo.review.r1", "task_id": "demo", "revision": 1, "iteration": 1,
            "lens": "general", "mode": "delivery", "created_at": common.utc_now(), "reviewer": "Evaluator",
            "dossier": {"path": d_rel, "sha256": common.sha256_file(p.root / d_rel), "source_digest": dossier["source_digest"]},
            "verdict": "CHANGES_REQUESTED", "summary": "to_csv does not quote commas.",
            "criteria_assessment": [{"criterion_ref": "AC1", "status": "MET", "basis": "both", "note": "ok"}, {"criterion_ref": "AC2", "status": "MET", "basis": "evidence", "note": "ok"}],
            "findings": [{"id": "F1", "severity": "major", "category": "correctness", "title": "to_csv does not quote values that contain commas",
                          "description": "A value like 'a,b' makes an ambiguous row.", "status": "open",
                          "location": {"path": "src/exporter.py", "lines": "1-2", "sha256": common.sha256_file(p.root / "src/exporter.py")},
                          "criterion_refs": ["AC1"], "evidence": "Read src/exporter.py: values are joined without quoting.",
                          "recommendation": "Quote values with commas", "change_kind": "fix",
                          "verification_hint": {"instruction": fx.PY_CHECK_3, "expected_result": "exit code 0", "match": {"exit_code": 0}}}],
            "test_assessment": {"adequacy": "gaps", "notes": "happy path only", "gaps": [
                {"id": "T1", "target": "tests/test_exporter.py", "description": "no test for commas", "suggested_check": {"instruction": fx.PY_CHECK_2, "expected_result": "exit code 0"}}]},
            "kb_learnings": [{"id": "L1", "type": "lesson", "statement": "CSV exporters must quote values containing the delimiter"},
                             {"id": "L2", "type": "decision", "statement": "Use RFC 4180 quoting for every CSV output of the project"}],
            "limits": [],
        }
        p.dump("WORKFLOW_HANDOFFS/demo/reflection/review.r1.json", review)
        cls.cli("validate", "WORKFLOW_HANDOFFS/demo/reflection/review.r1.json")
        cls.next()
        cls.cli("reflect", "gate", "demo", expect=1)
        cls.cli("orch", "decide", "demo", "iterate", "--reason", "fix the quoting")
        cls.next()
        cls.cli("reflect", "seed", "demo")
        cls.next()
        cls.cli("orch", "iterate", "demo")
        cls.next()
        cls.cli("mb", "pack", "demo", "--query", "csv quoting exporter")
        cls.next()
        cls.cli("orch", "optimize", "demo", "--from-seed", "WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json")
        cls.change_prompt = cls.next()["prompt"]
        request2 = orch.latest_request(p.root, "demo", 2)
        seed = common.load_object(p.root / "WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json")
        brief2 = p.author_brief("demo", criteria=("AC1", "AC2", "AC3"), extra_artifacts=request2[2]["envelope"]["artifacts"], objective="Quote CSV values that contain commas",
                                change={"kind": "fix", "baseline_plan": {"path": seed["baseline_plan"]["path"], "revision": 1}, "trigger": seed["change"]["trigger"]})
        cls.next()
        prompt2 = p.author_prompt("demo", brief2)
        cls.next()
        plan2 = p.author_plan("demo", prompt2, [
            p.step("step-1", "Create src/exporter.py with to_csv", ["src/exporter.py"], "AC1"),
            p.step("step-2", "Create tests/test_exporter.py", ["tests/test_exporter.py"], "AC2", ["step-1"]),
            p.step("step-3", "Quote values that contain commas", ["src/exporter.py"], "AC3", ["step-2"])])
        cls.next()
        approved2 = p.approve(plan2)
        cls.next()
        p.run_step("demo", approved2, "step-3", {"src/exporter.py": fx.EXPORTER_SRC_FIXED}, ["AC3"])
        cls.next()
        cls.cli("reflect", "dossier", "demo")
        dossier2 = p.load("WORKFLOW_HANDOFFS/demo/reflection/dossier.r2.json")
        d2_rel = "WORKFLOW_HANDOFFS/demo/reflection/dossier.r2.json"
        review2 = dict(review, review_id="demo.review.r2", revision=2, iteration=2, created_at=common.utc_now(), verdict="APPROVE", summary="Quoting fixed.",
                       dossier={"path": d2_rel, "sha256": common.sha256_file(p.root / d2_rel), "source_digest": dossier2["source_digest"]},
                       findings=[], previous_findings=[{"ref": "F1@r1", "status": "resolved", "note": "AC3 passes"}],
                       criteria_assessment=[{"criterion_ref": c, "status": "MET", "basis": "both", "note": "ok"} for c in ("AC1", "AC2", "AC3")],
                       test_assessment={"adequacy": "adequate", "notes": "ok", "gaps": []})
        p.dump("WORKFLOW_HANDOFFS/demo/reflection/review.r2.json", review2)
        cls.cli("validate", "WORKFLOW_HANDOFFS/demo/reflection/review.r2.json")
        cls.cli("reflect", "gate", "demo")
        cls.next()
        cls.cli("orch", "decide", "demo", "accept", "--reason", "all criteria met")
        cls.next()
        cls.cli("reflect", "learn", "demo")
        cls.next()
        proposal = "WORKFLOW_HANDOFFS/demo/context/proposals/kb-proposal.p1.json"
        digest = mb_ops.proposal_digest(common.load_object(p.root / proposal))
        cls.cli("mb", "approve", proposal, "--confirm", digest[:8], "--statement", "reviewed and approved", "--approver", "tester")
        cls.next()
        cls.cli("mb", "apply", proposal)
        cls.cli("mb", "apply", proposal, "--apply")
        cls.next()
        cls.cli("orch", "close", "demo", "--outcome", "accepted", "--reason", "delivered and evaluated")
        cls.next()

    def test_the_orchestrator_walks_every_stage_in_order(self):
        self.assertEqual(self.phases, [
            ("optimize", None, "Orchestrator"), ("workflow", "brief-needed", "Promptizer"), ("workflow", "prompt-needed", "Prompter"),
            ("workflow", "plan-needed", "Planner"), ("workflow", "plan-review", "HUMAN"), ("workflow", "execute", "Executor"),
            ("evaluate", "dossier", "Evaluator"), ("evaluate", "review", "Evaluator"), ("decide", "ITERATE", "HUMAN"),
            ("improve", "iterate", "Optimizer"), ("next-iteration", "iterate", "HUMAN"), ("context", None, "Memory Keeper"),
            ("optimize", None, "Orchestrator"), ("workflow", "change-brief-needed", "Promptizer"), ("workflow", "change-prompt-needed", "Prompter"),
            ("workflow", "change-plan-needed", "Planner"), ("workflow", "plan-review", "HUMAN"), ("workflow", "execute", "Executor"),
            ("evaluate", "dossier", "Evaluator"), ("decide", "ACCEPT", "HUMAN"), ("memory-update", "propose", "Memory Keeper"),
            ("memory-update", "approve", "HUMAN"), ("memory-update", "apply", "Memory Keeper"), ("close", "accept", "HUMAN"), ("closed", "accepted", "none"),
        ])

    def test_the_change_prompt_carries_the_seed_to_the_promptizer(self):
        for needle in ("CHANGE to delivered work (kind=fix)", "WORKFLOW_HANDOFFS/demo/brief.r2.json", "change-seed.r1.json", "request.r2.md"):
            self.assertIn(needle, self.change_prompt)

    def test_the_change_brief_indexes_the_pack_of_its_own_iteration(self):
        p = self.project
        artifacts = {item["id"]: item["path"] for item in p.load("WORKFLOW_HANDOFFS/demo/brief.r2.json")["artifacts"]}
        self.assertEqual(artifacts["KB-PACK"], "WORKFLOW_HANDOFFS/demo/context/kb-pack.r2.md")
        self.assertEqual(artifacts["SD-KB-PACK"], "WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.md")
        self.assertEqual(artifacts["REQ"], "WORKFLOW_HANDOFFS/demo/orchestration/request.r2.md")
        for name in ("brief.r1", "brief.r2", "prompt.r1", "prompt.r2", "plan.r1", "plan.r2"):
            for item in p.load("WORKFLOW_HANDOFFS/demo/%s.json" % name)["artifacts"]:  # packs and requests are indexed through their Markdown twin
                self.assertIsNone(re.search(r"/(kb-pack|request)\.r\d+\.json$", item["path"]), "%s indexes %s" % (name, item["path"]))

    def test_the_artifacts_wfx_wrote_validate(self):
        root = self.project.root
        for rel in ("WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.json", "WORKFLOW_HANDOFFS/demo/context/kb-pack.r2.json",
                    "WORKFLOW_HANDOFFS/demo/orchestration/request.r1.json", "WORKFLOW_HANDOFFS/demo/orchestration/request.r2.json",
                    "WORKFLOW_HANDOFFS/demo/reflection/dossier.r1.json", "WORKFLOW_HANDOFFS/demo/reflection/dossier.r2.json",
                    "WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json", "WORKFLOW_HANDOFFS/demo/reflection/review.r1.json",
                    "WORKFLOW_HANDOFFS/demo/reflection/review.r2.json", "WORKFLOW_HANDOFFS/demo/context/proposals/kb-proposal.p1.approved.json",
                    "WORKFLOW_HANDOFFS/demo/context/proposals/kb-applied.p1.json"):
            self.assertIn("VALID", self.cli("validate", rel), rel)
        events = [e["type"] for e in orch.read_events(root, "demo")]
        self.assertEqual(events, ["loop-opened", "decision", "iteration-started", "decision", "loop-closed"])

    def test_the_agent_workflow_artifacts_are_untouched_and_complete(self):
        p = self.project
        status = json.loads(p.wf("status", "demo", "--json").stdout)
        self.assertEqual((status["phase"], status["plan"]["revision"], status["plan"]["done"], status["plan"]["total"]), ("done", 2, 3, 3))
        self.assertEqual(status["blockers"], [])
        for rel in ("brief.r1", "brief.r2", "prompt.r1", "prompt.r2", "plan.r1.approved", "plan.r2.approved", "report.step-3.r1"):
            p.validate("WORKFLOW_HANDOFFS/demo/%s.json" % rel)

    def test_the_memory_bank_was_updated_only_through_the_approved_proposal(self):
        root = self.project.root
        self.assertIn("[CONV-3] CSV exporters must quote values containing the delimiter (demo)", (root / "memory-bank/conventions.md").read_text(encoding="utf-8"))
        self.assertTrue(list((root / "memory-bank/decisions").glob("ADR-0001-*.md")))
        self.assertTrue((root / "memory-bank/.history/demo.kbp1/conventions.md").is_file())

    def test_wf_status_and_next_do_not_see_the_wfx_files_that_no_envelope_indexes(self):
        p = self.project
        wf = wfbridge.find_wf(p.root)
        expected = {name: json.loads(p.wf(name, "demo", "--json").stdout) for name in ("status", "next")}
        copy_root = Path(tempfile.mkdtemp(prefix="wfx-compat-")) / "proj with space"
        try:
            shutil.copytree(p.root, copy_root)
            task = copy_root / "WORKFLOW_HANDOFFS" / "demo"
            for rel in ("orchestration/events", "context/proposals"):
                shutil.rmtree(task / rel)
            for pattern in ("orchestration/request.r*.json", "context/kb-pack.r*.json", "reflection/dossier.r*.md", "reflection/change-seed.r1.md"):
                for path in task.glob(pattern):
                    path.unlink()
            shutil.rmtree(copy_root / "memory-bank")
            (copy_root / "project-context.md").unlink()
            for name in ("status", "next"):
                done = wfbridge.run_wf(copy_root, wf, name, "demo", "--json", "--root", str(copy_root))
                self.assertEqual(json.loads(done.stdout), expected[name], name)
        finally:
            shutil.rmtree(copy_root.parent, ignore_errors=True)

    def test_what_the_envelopes_index_is_required_by_wf(self):
        p = self.project
        seed = p.root / "WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json"
        saved = seed.read_bytes()
        seed.unlink()
        try:
            done = p.wf("validate", "WORKFLOW_HANDOFFS/demo/brief.r2.json", "--check-files", expect=1)
            self.assertIn("Missing artifact", done.stdout + done.stderr)
        finally:
            seed.write_bytes(saved)
        p.validate("WORKFLOW_HANDOFFS/demo/brief.r2.json")

    def test_a_frozen_pack_survives_live_kb_changes_but_not_tampering(self):
        p = self.project
        brief = "WORKFLOW_HANDOFFS/demo/brief.r1.json"
        self.assertTrue(any(item["id"] == "KB-PACK" for item in p.load(brief)["artifacts"]))
        live = p.root / "memory-bank" / "architecture.md"
        original = live.read_bytes()
        live.write_bytes(original + b"\n- [ARCH-9] changed after the pack was frozen\n")
        try:
            p.validate(brief)  # still valid: the envelope indexes the frozen copy, not the live file
            self.assertIn("stale", self.cli("mb", "drift", "demo", expect=1))
        finally:
            live.write_bytes(original)
        pack = p.root / "WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.md"
        saved = pack.read_bytes()
        pack.write_bytes(saved + b"\nedited\n")
        try:
            done = p.wf("validate", brief, "--check-files", expect=1)
            self.assertIn("Stale artifact", done.stdout + done.stderr)
        finally:
            pack.write_bytes(saved)
        p.validate(brief)


if __name__ == "__main__":
    unittest.main()
