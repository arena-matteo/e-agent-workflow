import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kbfiles  # noqa: E402
import wf_fixture as fx  # noqa: E402
from wfxlib import common, mb, reflect, wfbridge  # noqa: E402
from wfxlib.common import WfxError  # noqa: E402


def finding(fid="F1", severity="major", **extra):
    base = {
        "id": fid, "severity": severity, "category": "correctness", "title": "to_csv does not quote values that contain commas",
        "description": "A value like 'a,b' produces an ambiguous row.", "status": "open",
        "location": {"path": "src/exporter.py", "lines": "1-2"}, "criterion_refs": ["AC1"],
        "evidence": "Read src/exporter.py: values are joined without quoting.", "recommendation": "Quote values with commas",
        "change_kind": "fix",
        "verification_hint": {"instruction": fx.PY_CHECK_3, "expected_result": "exit code 0", "match": {"exit_code": 0}},
    }
    base.update(extra)
    return base


_SHARED = {}


def shared():
    """One delivered task shared by every test class of this module (built once, copied per test)."""
    if "project" not in _SHARED:
        project = fx.Project()
        try:
            project.deliver("demo")
            status = wfbridge.wf_status(project.root, wfbridge.find_wf(project.root), "demo")
        except BaseException:
            project.cleanup()
            raise
        _SHARED["project"], _SHARED["status"] = project, status
    return _SHARED["project"], _SHARED["status"]


def tearDownModule():
    project = _SHARED.pop("project", None)
    if project is not None:
        project.cleanup()


@fx.requires_wf
class ReflectCase(unittest.TestCase):
    base = None
    status = None
    FAST = True  # patch the two slow wf calls (status, validate) with results captured from the real tool

    @classmethod
    def setUpClass(cls):
        cls.base, cls.status = shared()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wfx-refl-"))
        self.root = self.tmp / "proj with space"
        shutil.copytree(self.base.root, self.root)
        self.wf = wfbridge.find_wf(self.root)
        self.slug = "demo"
        if self.FAST:
            for name, replacement in (("wf_status", lambda root, wf, slug: copy.deepcopy(self.status)), ("wf_validate", lambda *a, **k: (True, []))):
                patcher = mock.patch.object(wfbridge, name, replacement)
                patcher.start()
                self.addCleanup(patcher.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- helpers
    def dossier(self):
        number, files, document = reflect.build_dossier(self.root, self.slug, self.wf)
        return document, common.rel_posix(files[0], self.root)

    def review(self, info, verdict="APPROVE", findings=(), iteration=1, revision=1, lens="general", **overrides):
        document, rel = info
        statuses = overrides.pop("statuses", {})
        data = {
            "kind": "review", "version": "1.0", "review_id": "demo.review%s.r%d" % ("" if lens == "general" else "." + lens, revision),
            "task_id": "demo", "revision": revision, "iteration": iteration, "lens": lens, "mode": "delivery",
            "created_at": common.utc_now(), "reviewer": "Evaluator",
            "dossier": {"path": rel, "sha256": common.sha256_file(self.root / rel), "source_digest": document["source_digest"]},
            "verdict": verdict, "summary": "summary",
            "criteria_assessment": [{"criterion_ref": c["id"], "status": statuses.get(c["id"], "MET"), "basis": "both", "note": "ok"} for c in document["criteria"]],
            "findings": [copy.deepcopy(item) for item in findings],
            "test_assessment": {"adequacy": "adequate", "notes": "ok", "gaps": []}, "kb_learnings": [], "limits": [],
        }
        data.update(overrides)
        return data

    def write(self, review, name=None):
        suffix = "" if review["lens"] == "general" else "." + review["lens"]
        rel = "WORKFLOW_HANDOFFS/demo/reflection/%s" % (name or "review%s.r%d.json" % (suffix, review["revision"]))
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(review, indent=2), encoding="utf-8")
        return rel


class DossierRealTests(ReflectCase):
    """The only tests that run the real ``wf validate`` for every artifact."""

    FAST = False

    def test_dossier_describes_the_delivery(self):
        document, rel = self.dossier()
        self.assertEqual(rel, "WORKFLOW_HANDOFFS/demo/reflection/dossier.r1.json")
        workflow = document["workflow"]
        self.assertEqual((workflow["phase"], workflow["steps_source"]), ("done", "wf"))
        self.assertEqual([(s["id"], s["state"], s["changed_paths"]) for s in workflow["steps"]],
                         [("step-1", "PASS", ["src/exporter.py"]), ("step-2", "PASS", ["tests/test_exporter.py"])])
        self.assertEqual([(c["id"], c["status"], c["steps"]) for c in document["criteria"]], [("AC1", "PASS", ["step-1"]), ("AC2", "PASS", ["step-2"])])
        evidence = document["criteria"][0]["results"][0]
        self.assertTrue(evidence["evidence_ref"]["current"])
        self.assertEqual(evidence["evidence_summary"]["exit_code"], 0)
        self.assertEqual([(d["path"], d["in_scope"], d["kind"]) for d in document["delivered"]],
                         [("src/exporter.py", True, "file"), ("tests/test_exporter.py", True, "file")])
        self.assertEqual(document["delivered"][0]["sha256"], common.sha256_file(self.root / "src/exporter.py"))
        self.assertTrue(document["integrity"]["all_ok"])
        self.assertEqual(len(document["integrity"]["artifacts"]), 5)
        self.assertEqual(document["signals"], [])
        self.assertEqual(document["kb"]["drift"], "none")
        text = (self.root / "WORKFLOW_HANDOFFS/demo/reflection/dossier.r1.md").read_text(encoding="utf-8")
        for needle in ("## Trace matrix", "## Delivered files", "src/exporter.py", "skills/reflection-loop/references/rubric.md"):
            self.assertIn(needle, text)

    def test_tampered_evidence_is_a_blocker_signal_and_fails_integrity(self):
        path = self.root / "WORKFLOW_HANDOFFS/demo/evidence/step-1.AC1.r1.json"
        path.write_text(path.read_text(encoding="utf-8").replace('"exit_code": 0', '"exit_code": 1'), encoding="utf-8")
        info = self.dossier()
        document = info[0]
        kinds = {item["kind"]: item["severity_hint"] for item in document["signals"]}
        self.assertEqual(kinds["evidence-stale"], "blocker")
        self.assertEqual(kinds["integrity-failed"], "blocker")
        self.assertFalse(document["integrity"]["all_ok"])
        self.assertFalse(document["criteria"][0]["results"][0]["evidence_ref"]["current"])
        errors = reflect.validate_review(self.root, self.review(info, "APPROVE"))[0]
        self.assertTrue(any("not validated" in e for e in errors))
        self.assertEqual(reflect.validate_review(self.root, self.review(info, "BLOCKED", limits=["evidence was tampered with"]))[0], [])


class DossierTests(ReflectCase):
    def test_source_digest_follows_the_delivery(self):
        first = reflect.assemble_dossier(self.root, self.slug, self.wf)["source_digest"]
        self.assertEqual(first, reflect.assemble_dossier(self.root, self.slug, self.wf)["source_digest"])
        (self.root / "src/exporter.py").write_text("def to_csv(values):\n    return ''\n", encoding="utf-8")
        self.assertNotEqual(first, reflect.assemble_dossier(self.root, self.slug, self.wf)["source_digest"])

    def test_dossier_revisions_are_create_only(self):
        self.dossier()
        number, files, _ = reflect.build_dossier(self.root, self.slug, self.wf)
        self.assertEqual((number, [p.name for p in files]), (2, ["dossier.r2.json", "dossier.r2.md"]))

    def test_tampered_evidence_is_a_blocker_signal(self):
        path = self.root / "WORKFLOW_HANDOFFS/demo/evidence/step-1.AC1.r1.json"
        path.write_text(path.read_text(encoding="utf-8").replace('"exit_code": 0', '"exit_code": 1'), encoding="utf-8")
        document = reflect.assemble_dossier(self.root, self.slug, self.wf)
        self.assertIn(("evidence-stale", "blocker"), [(s["kind"], s["severity_hint"]) for s in document["signals"]])
        self.assertFalse(document["criteria"][0]["results"][0]["evidence_ref"]["current"])

    def test_frozen_path_touched_is_a_blocker_signal(self):
        kbfiles.fill(self.root)
        self.edit_frozen = (self.root / "memory-bank" / "safety.md")
        self.edit_frozen.write_text(self.edit_frozen.read_text(encoding="utf-8").replace("`src/core.py`", "`src/exporter.py`"), encoding="utf-8")
        mb.write_index(mb.load_kb(self.root), apply=True)
        mb.build_pack(self.root, "demo", query="csv")
        document = reflect.assemble_dossier(self.root, self.slug, self.wf)
        self.assertEqual(document["kb"]["frozen_violations"], ["src/exporter.py"])
        self.assertIn(("frozen-touched", "blocker"), [(s["kind"], s["severity_hint"]) for s in document["signals"]])
        self.assertEqual(document["kb"]["pack"]["revision"], 1)

    def test_kb_drift_is_a_minor_signal(self):
        kbfiles.fill(self.root)
        mb.build_pack(self.root, "demo")
        (self.root / "memory-bank" / "architecture.md").write_text(
            (self.root / "memory-bank" / "architecture.md").read_text(encoding="utf-8") + "\n- [ARCH-3] changed\n", encoding="utf-8")
        document = reflect.assemble_dossier(self.root, self.slug, self.wf)
        self.assertEqual(document["kb"]["drift"], "stale")
        self.assertIn(("kb-drift", "minor"), [(s["kind"], s["severity_hint"]) for s in document["signals"]])

    def test_works_without_wf_but_says_so(self):
        document = reflect.assemble_dossier(self.root, self.slug, None)
        self.assertEqual(document["workflow"]["steps_source"], "fallback")
        self.assertEqual([c["status"] for c in document["criteria"]], ["PASS", "PASS"])
        self.assertEqual((document["integrity"]["checked"], document["integrity"]["all_ok"]), (False, None))
        self.assertIn("integrity-unchecked", [s["kind"] for s in document["signals"]])

    def test_unknown_task_and_task_without_approved_plan(self):
        with self.assertRaises(WfxError):
            reflect.assemble_dossier(self.root, "nope", self.wf)
        (self.root / "WORKFLOW_HANDOFFS" / "empty").mkdir()
        with self.assertRaises(WfxError) as raised:
            reflect.assemble_dossier(self.root, "empty", self.wf)
        self.assertIn("no approved plan", str(raised.exception))


class ReviewValidationTests(ReflectCase):
    def setUp(self):
        super().setUp()
        self.info = self.dossier()

    def check(self, review, **kwargs):
        return reflect.validate_review(self.root, review, **kwargs)

    def test_a_clean_approval_is_valid(self):
        self.assertEqual(self.check(self.review(self.info)), ([], []))

    def test_dossier_binding(self):
        review = self.review(self.info)
        review["dossier"]["source_digest"] = "0" * 64
        self.assertTrue(any("source_digest" in e for e in self.check(review)[0]))
        review = self.review(self.info)
        review["dossier"]["sha256"] = "1" * 64
        self.assertTrue(any("changed after the review" in e for e in self.check(review)[0]))
        review = self.review(self.info, task_id="other")
        self.assertTrue(any("different tasks" in e for e in self.check(review)[0]))

    def test_criteria_coverage(self):
        review = self.review(self.info)
        review["criteria_assessment"].pop()
        review["criteria_assessment"].append({"criterion_ref": "AC9", "status": "MET", "basis": "none", "note": ""})
        review["criteria_assessment"].append(dict(review["criteria_assessment"][0]))
        errors = self.check(review)[0]
        self.assertTrue(any("lacks criterion AC2" in e for e in errors))
        self.assertTrue(any("unknown criterion AC9" in e for e in errors))
        self.assertTrue(any("AC1 is assessed more than once" in e for e in errors))

    def test_verdict_rules(self):
        serious = [finding()]
        cases = {
            "APPROVE with open major": (self.review(self.info, "APPROVE", serious), "APPROVE with open blocker/major"),
            "APPROVE with unmet criterion": (self.review(self.info, "APPROVE", statuses={"AC1": "NOT_MET"}), "NOT_MET or PARTIAL"),
            "APPROVE with unverifiable": (self.review(self.info, "APPROVE", statuses={"AC2": "UNVERIFIABLE"}), "UNVERIFIABLE"),
            "reservations without reason": (self.review(self.info, "APPROVE_WITH_RESERVATIONS"), "must say why"),
            "reservations with open major": (self.review(self.info, "APPROVE_WITH_RESERVATIONS", serious), "use CHANGES_REQUESTED"),
            "changes without findings": (self.review(self.info, "CHANGES_REQUESTED"), "needs an open blocker/major"),
            "blocked without limits": (self.review(self.info, "BLOCKED"), "needs `limits`"),
        }
        for name, (review, needle) in cases.items():
            with self.subTest(name):
                self.assertTrue(any(needle in e for e in self.check(review)[0]), self.check(review))
        for review in (
            self.review(self.info, "CHANGES_REQUESTED", serious),
            self.review(self.info, "CHANGES_REQUESTED", statuses={"AC1": "PARTIAL"}),
            self.review(self.info, "APPROVE_WITH_RESERVATIONS", [finding("F2", "minor")]),
            self.review(self.info, "APPROVE_WITH_RESERVATIONS", statuses={"AC2": "UNVERIFIABLE"}),
            self.review(self.info, "BLOCKED", limits=["could not run the code"]),
            self.review(self.info, "APPROVE", [finding("F9", "major", status="resolved")]),
        ):
            self.assertEqual(self.check(review)[0], [], review["verdict"])

    def test_finding_rules(self):
        cases = {
            "no evidence": (finding(evidence=None), "needs evidence"),
            "no anchor": (finding(location=None, criterion_refs=[]), "give a location"),
            "unknown criterion": (finding(criterion_refs=["AC7"]), "unknown criterion AC7"),
        }
        for name, (item, needle) in cases.items():
            with self.subTest(name):
                item = {key: value for key, value in item.items() if value is not None}
                errors = self.check(self.review(self.info, "CHANGES_REQUESTED", [item]))[0]
                self.assertTrue(any(needle in e for e in errors), errors)
        duplicate = self.check(self.review(self.info, "CHANGES_REQUESTED", [finding(), finding()]))[0]
        self.assertTrue(any("used more than once" in e for e in duplicate))

    def test_stale_or_missing_locations_are_warnings(self):
        item = finding(location={"path": "src/exporter.py", "sha256": "0" * 64})
        warnings = self.check(self.review(self.info, "CHANGES_REQUESTED", [item]))[1]
        self.assertTrue(any("changed since the finding" in w for w in warnings))
        item = finding(location={"path": "src/gone.py"})
        self.assertTrue(any("does not exist" in w for w in self.check(self.review(self.info, "CHANGES_REQUESTED", [item]))[1]))

    def test_schema_and_secrets(self):
        review = self.review(self.info, verdict="MAYBE")
        self.assertTrue(any("verdict" in e for e in self.check(review)[0]))
        review = self.review(self.info, summary="the password: hunter2hunter2 works")
        self.assertTrue(any("secret" in e for e in self.check(review)[0]))
        review = self.review(self.info)
        review["extra"] = 1
        self.assertTrue(self.check(review)[0])

    def test_iteration_follows_the_history(self):
        self.assertTrue(any("iteration is 2" in e for e in self.check(self.review(self.info, iteration=2))[0]))
        self.write(self.review(self.info, "CHANGES_REQUESTED", [finding()]))
        (self.root / "src/exporter.py").write_text("def to_csv(values):\n    return 'changed'\n", encoding="utf-8")
        second = self.dossier()
        self.assertEqual(second[1].endswith("dossier.r2.json"), True)
        ok = self.review(second, "CHANGES_REQUESTED", [finding(prior_ref="F1@r1")], iteration=2, revision=2)
        self.assertEqual(self.check(ok)[0], [])
        wrong = self.review(second, "CHANGES_REQUESTED", [finding()], iteration=1, revision=2)
        self.assertTrue(any("iteration is 1" in e for e in self.check(wrong)[0]))
        silent = self.review(second, "CHANGES_REQUESTED", [finding("F2", title="something else entirely here")], iteration=2, revision=2)
        self.assertTrue(any("F1@r1 is not accounted for" in w for w in self.check(silent)[1]))

    def test_blocker_signals_forbid_approval(self):
        path = self.root / "WORKFLOW_HANDOFFS/demo/evidence/step-2.AC2.r1.json"
        path.write_text(path.read_text(encoding="utf-8").replace("true", "false"), encoding="utf-8")
        info = self.dossier()
        errors = self.check(self.review(info, "APPROVE"))[0]
        self.assertTrue(any("blocker signals" in e for e in errors))
        self.assertTrue(any("blocker signals" in e for e in self.check(self.review(info, "APPROVE_WITH_RESERVATIONS", limits=["x"]))[0]))
        self.assertEqual(self.check(self.review(info, "CHANGES_REQUESTED", [finding()]))[0], [])


class GateTests(ReflectCase):
    def gate(self, **kwargs):
        return reflect.gate(self.root, self.slug, self.wf, **kwargs)

    def test_recommendations(self):
        self.assertEqual(self.gate()["recommendation"], "RE-REVIEW")
        info = self.dossier()
        self.assertIn("no review of dossier r1", self.gate()["reasons"][0])
        self.write(self.review(info, "APPROVE"))
        accepted = self.gate()
        self.assertEqual((accepted["recommendation"], accepted["iteration"], accepted["verdict"]), ("ACCEPT", 1, "APPROVE"))
        (self.root / "WORKFLOW_HANDOFFS/demo/reflection/review.r1.json").unlink()
        self.write(self.review(info, "APPROVE_WITH_RESERVATIONS", [finding("F2", "minor")]))
        self.assertEqual(self.gate()["recommendation"], "ACCEPT_WITH_RESERVATIONS")
        (self.root / "WORKFLOW_HANDOFFS/demo/reflection/review.r1.json").unlink()
        self.write(self.review(info, "CHANGES_REQUESTED", [finding()]))
        iterate = self.gate()
        self.assertEqual((iterate["recommendation"], iterate["counts"]["major"]), ("ITERATE", 1))
        self.assertEqual(self.gate(max_iterations=1)["recommendation"], "ESCALATE")
        (self.root / "WORKFLOW_HANDOFFS/demo/reflection/review.r1.json").unlink()
        self.write(self.review(info, "BLOCKED", limits=["tests could not be run"]))
        self.assertEqual(self.gate()["recommendation"], "ESCALATE")

    def test_a_changed_delivery_makes_the_review_stale(self):
        info = self.dossier()
        self.write(self.review(info, "APPROVE"))
        self.assertEqual(self.gate()["recommendation"], "ACCEPT")
        (self.root / "src/exporter.py").write_text("def to_csv(values):\n    return ''\n", encoding="utf-8")
        stale = self.gate()
        self.assertEqual((stale["recommendation"], stale["stale"]), ("RE-REVIEW", True))

    def test_an_invalid_review_is_not_trusted(self):
        info = self.dossier()
        self.write(self.review(info, "APPROVE", [finding()]))
        result = self.gate()
        self.assertEqual(result["recommendation"], "RE-REVIEW")
        self.assertIn("APPROVE with open blocker/major", result["reasons"][0])

    def test_no_progress_between_iterations_escalates(self):
        first = self.dossier()
        self.write(self.review(first, "CHANGES_REQUESTED", [finding()]))
        (self.root / "src/exporter.py").write_text("def to_csv(values):\n    return ','.join(map(str, values))\n", encoding="utf-8")
        second = self.dossier()
        self.write(self.review(second, "CHANGES_REQUESTED", [finding(prior_ref="F1@r1")], iteration=2, revision=2))
        result = self.gate()
        self.assertEqual((result["recommendation"], result["stalled"], result["iteration"]), ("ESCALATE", True, 2))
        self.assertIn("no progress", result["reasons"][0])

    def test_real_progress_keeps_iterating(self):
        first = self.dossier()
        self.write(self.review(first, "CHANGES_REQUESTED", [finding(), finding("F2", title="Tests miss the empty list case", category="tests", location={"path": "tests/test_exporter.py"})]))
        (self.root / "src/exporter.py").write_text("def to_csv(values):\n    return ','.join(map(str, values))\n", encoding="utf-8")
        second = self.dossier()
        self.write(self.review(second, "CHANGES_REQUESTED", [finding("F2", title="Tests miss the empty list case", category="tests", location={"path": "tests/test_exporter.py"}, prior_ref="F2@r1")],
                               iteration=2, revision=2, previous_findings=[{"ref": "F1@r1", "status": "resolved"}]))
        result = self.gate()
        self.assertEqual((result["recommendation"], result["stalled"], result["resolved"]), ("ITERATE", False, 1))
        self.assertEqual(self.gate(max_iterations=2)["recommendation"], "ESCALATE")

    def test_multiple_lenses_take_the_worst_verdict(self):
        info = self.dossier()
        self.write(self.review(info, "APPROVE"))
        self.write(self.review(info, "CHANGES_REQUESTED", [finding("S1", category="security", title="Unescaped formula injection in cells", location={"path": "src/exporter.py"})], lens="security"))
        result = self.gate()
        self.assertEqual((result["recommendation"], result["verdict"], len(result["reviews"])), ("ITERATE", "CHANGES_REQUESTED", 2))


class SeedTests(ReflectCase):
    def setUp(self):
        super().setUp()
        self.info = self.dossier()

    def test_seed_from_a_review(self):
        gaps = [{"id": "T1", "target": "tests/test_exporter.py", "description": "no comma case", "suggested_check": {"instruction": fx.PY_CHECK_2, "expected_result": "exit code 0"}}]
        review = self.review(self.info, "CHANGES_REQUESTED", [
            finding(), finding("F2", "minor", category="docs", title="Docstring missing", change_kind=None, location={"path": "src/exporter.py"}, criterion_refs=[], recommendation=None, verification_hint=None),
            finding("F3", "major", category="scope", title="Add a JSON exporter too", change_kind="change_request", location={"path": "docs/api.md"}, criterion_refs=[])],
            test_assessment={"adequacy": "gaps", "notes": "n", "gaps": gaps})
        review["findings"] = [{k: v for k, v in item.items() if v is not None} for item in review["findings"]]
        self.write(review)
        number, files, seed = reflect.make_seed(self.root, self.slug, self.wf)
        self.assertEqual((number, [p.name for p in files]), (1, ["change-seed.r1.json", "change-seed.r1.md"]))
        self.assertEqual(seed["change"]["kind"], "fix")
        self.assertEqual([item["id"] for item in seed["envelope"]["facts"]], ["SD-F1"])
        self.assertEqual(seed["baseline_plan"], {"path": "WORKFLOW_HANDOFFS/demo/plan.r1.approved.json", "revision": 1,
                                                  "sha256": common.sha256_file(self.root / "WORKFLOW_HANDOFFS/demo/plan.r1.approved.json")})
        ids = [item["id"] for item in seed["envelope"]["artifacts"]]
        self.assertEqual(ids, ["SD-PLAN", "SD-RPT-step-1", "SD-RPT-step-2", "SD-REVIEW", "SD-DOSSIER"])
        for item in seed["envelope"]["artifacts"]:
            self.assertEqual(item["sha256"], common.sha256_file(self.root / item["path"]))
        self.assertEqual(seed["candidate_criteria"]["change"][0]["verification"]["instruction"], fx.PY_CHECK_3)
        self.assertTrue(seed["candidate_criteria"]["change"][0]["condition"].startswith("Finding F1 is resolved: "))
        self.assertEqual([item["id"] for item in seed["candidate_criteria"]["regression"]], ["REG1", "REG2"])
        self.assertEqual(seed["test_seeds"][0]["plan_role"], "pin")
        self.assertEqual(seed["affected_paths"], ["src/exporter.py", "tests/test_exporter.py"])
        self.assertTrue(any("F3 (change_request)" in item for item in seed["deferred"]))
        self.assertTrue(any("F2 (minor)" in item for item in seed["deferred"]))
        self.assertIn("brief.r2.json", seed["promptizer_handoff"])
        self.assertIn("CHANGE kind=fix task=demo", seed["promptizer_handoff"])
        markdown = (self.root / "WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.md").read_text(encoding="utf-8")
        self.assertIn("Paste-ready text for the Promptizer", markdown)

    def test_the_seed_indexes_the_pack_markdown_with_its_digest(self):
        kbfiles.fill(self.root)
        mb.build_pack(self.root, self.slug, query="csv")
        info = self.dossier()
        self.write(self.review(info, "CHANGES_REQUESTED", [finding()]))
        _, _, seed = reflect.make_seed(self.root, self.slug, self.wf)
        pack = [item for item in seed["envelope"]["artifacts"] if item["id"] == "KB-PACK"]
        self.assertEqual([item["path"] for item in pack], ["WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.md"])
        self.assertEqual(pack[0]["sha256"], common.sha256_file(self.root / pack[0]["path"]))
        (self.root / pack[0]["path"]).write_bytes(b"tampered\n")
        with self.assertRaises(WfxError) as raised:
            reflect.make_seed(self.root, self.slug, self.wf)
        self.assertIn("changed after it was written", str(raised.exception))

    def test_include_minor_and_scope_note(self):
        review = self.review(self.info, "CHANGES_REQUESTED", [finding(), finding("F2", "minor", title="Docstring missing", location={"path": "docs/readme.md"}, criterion_refs=[], recommendation="Add one")])
        self.write(review)
        _, _, seed = reflect.make_seed(self.root, self.slug, self.wf, include_minor=True)
        self.assertEqual([item["id"] for item in seed["envelope"]["facts"]], ["SD-F1", "SD-F2"])
        self.assertIn("outside the approved scope: docs/readme.md", seed["regression_hint"]["note"])

    def test_two_lenses_are_indexed_separately(self):
        self.write(self.review(self.info, "CHANGES_REQUESTED", [finding()]))
        self.write(self.review(self.info, "CHANGES_REQUESTED", [finding("S1", category="security", title="Formula injection in cells", location={"path": "src/exporter.py"})], lens="security"))
        _, _, seed = reflect.make_seed(self.root, self.slug, self.wf)
        self.assertEqual({item["id"] for item in seed["envelope"]["artifacts"]} & {"SD-REVIEW", "SD-REVIEW-security"}, {"SD-REVIEW", "SD-REVIEW-security"})
        self.assertEqual({item["id"] for item in seed["envelope"]["facts"]}, {"SD-F1", "SD-security-S1"})
        self.assertEqual(len(seed["from_review"]), 2)
        conditions = sorted(item["condition"] for item in seed["candidate_criteria"]["change"])
        self.assertTrue(conditions[0].startswith("Finding F1 is resolved: ") and conditions[1].startswith("Finding S1 (security lens) is resolved: "), conditions)

    def test_nothing_to_seed(self):
        with self.assertRaises(WfxError):
            reflect.make_seed(self.root, self.slug, self.wf)
        self.write(self.review(self.info, "APPROVE"))
        with self.assertRaises(WfxError) as raised:
            reflect.make_seed(self.root, self.slug, self.wf)
        self.assertIn("nothing to change", str(raised.exception))

    def test_an_invalid_review_is_not_seeded(self):
        self.write(self.review(self.info, "APPROVE", [finding()]))
        with self.assertRaises(WfxError):
            reflect.make_seed(self.root, self.slug, self.wf)

    def test_seed_revisions_are_create_only(self):
        self.write(self.review(self.info, "CHANGES_REQUESTED", [finding()]))
        first = reflect.make_seed(self.root, self.slug, self.wf)
        second = reflect.make_seed(self.root, self.slug, self.wf)
        self.assertEqual((first[0], second[0]), (1, 2))


class LearnTests(ReflectCase):
    def test_learnings_become_a_proposal(self):
        kbfiles.fill(self.root)
        info = self.dossier()
        learnings = [{"id": "L1", "type": "lesson", "statement": "Quote delimiters"}, {"id": "L2", "type": "decision", "statement": "Use RFC 4180 quoting"}]
        self.write(self.review(info, "APPROVE", kb_learnings=learnings))
        result = reflect.make_learning_proposal(self.root, self.slug, "memory-bank")
        self.assertEqual((result["ops"], result["path"]), (2, "WORKFLOW_HANDOFFS/demo/context/proposals/kb-proposal.p1.json"))
        document = common.load_object(self.root / result["path"])
        self.assertEqual(document["origin"]["type"], "review")
        self.assertEqual(document["author"], "Optimizer")

    def test_no_learnings_no_proposal(self):
        kbfiles.fill(self.root)
        self.write(self.review(self.dossier(), "APPROVE"))
        with self.assertRaises(WfxError):
            reflect.make_learning_proposal(self.root, self.slug, "memory-bank")


if __name__ == "__main__":
    unittest.main()
