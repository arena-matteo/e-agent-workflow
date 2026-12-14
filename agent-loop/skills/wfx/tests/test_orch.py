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
from wfxlib import common, mb, orch, reflect, wfbridge  # noqa: E402
from wfxlib.common import WfxError  # noqa: E402

SHA = "a" * 64


def seed_document(slug="demo"):
    return {
        "kind": "change-seed", "version": "1.0", "seed_id": "%s.seed.r1" % slug, "task_id": slug, "revision": 1, "iteration": 1,
        "created_at": common.utc_now(), "from_review": [{"path": "WORKFLOW_HANDOFFS/%s/reflection/review.r1.json" % slug, "sha256": SHA, "review_id": "%s.review.r1" % slug}],
        "change": {"kind": "fix", "trigger": "Review demo.review.r1: 1 open finding(s) after delivery", "observed": "F1: no quoting", "expected": "AC1 holds; quote values"},
        "baseline_plan": {"path": "WORKFLOW_HANDOFFS/%s/plan.r1.approved.json" % slug, "revision": 1, "sha256": SHA},
        "envelope": {"artifacts": [{"id": "SD-PLAN", "path": "WORKFLOW_HANDOFFS/%s/plan.r1.approved.json" % slug, "purpose": "Baseline", "sha256": SHA}],
                     "facts": [{"id": "SD-F1", "statement": "major correctness: no quoting", "source_ref": "SD-PLAN", "locator": "findings[F1]"}]},
        "affected_paths": ["src/exporter.py"],
        "candidate_criteria": {"change": [{"id": "CR1", "condition": "values are quoted", "verification": {"kind": "command", "instruction": "python -m unittest", "expected_result": "exit code 0", "match": {"exit_code": 0}}}],
                               "regression": [{"id": "REG1", "condition": "tests still pass", "verification": {"kind": "command", "instruction": "python -m unittest discover -s tests", "expected_result": "exit code 0"}}]},
        "constraints": ["Standard library only"], "out_of_scope": ["No change outside the findings"], "test_seeds": [],
        "regression_hint": {"suite_commands": ["python -m unittest discover -s tests"], "note": "n"}, "deferred": [],
        "promptizer_handoff": "Task demo: this is a CHANGE (kind=fix). Write the change brief to WORKFLOW_HANDOFFS/demo/brief.r2.json now.",
    }


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wfx-orch-"))
        self.root = self.tmp / "p"
        (self.root / "WORKFLOW_HANDOFFS" / "demo").mkdir(parents=True)
        (self.root / "src").mkdir()
        self.slug = "demo"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, rel, document):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def optimized(self, **extra):
        data = {"objective": "Add a to_csv function to src/exporter.py", "scope": {"allowed_paths": ["src", "tests"]},
                "acceptance_hints": [orch.parse_accept("python -m unittest discover -s tests => exit code 0")]}
        data.update(extra)
        return data


class LedgerTests(TmpCase):
    def test_events_are_numbered_create_only_files(self):
        event = orch.open_loop(self.root, "demo", "Add a CSV export", "ann")
        self.assertEqual((event["seq"], event["type"], event["actor"]), (1, "loop-opened", "ann"))
        orch.append_event(self.root, "demo", "note", {"text": "hi"}, "bob")
        names = sorted(p.name for p in (self.root / "WORKFLOW_HANDOFFS/demo/orchestration/events").iterdir())
        self.assertEqual(names, ["0001-loop-opened.json", "0002-note.json"])
        self.assertEqual([e["seq"] for e in orch.read_events(self.root, "demo")], [1, 2])

    def test_a_taken_sequence_number_is_skipped(self):
        orch.open_loop(self.root, "demo", "Add a CSV export")
        directory = self.root / "WORKFLOW_HANDOFFS/demo/orchestration/events"
        (directory / "0002-note.json").write_text(json.dumps({"kind": "loop-event", "version": "1.0", "task_id": "demo", "seq": 2, "at": common.utc_now(), "actor": "x", "type": "note", "data": {}}))
        added = orch.append_event(self.root, "demo", "note", {})
        self.assertEqual(added["seq"], 3)

    def test_open_loop_rules(self):
        with self.assertRaises(WfxError):
            orch.open_loop(self.root, "demo", "   ")
        with self.assertRaises(WfxError):
            orch.open_loop(self.root, "demo", "use password: hunter2hunter2 to log in")
        orch.open_loop(self.root, "demo", "Add a CSV export")
        with self.assertRaises(WfxError):
            orch.open_loop(self.root, "demo", "again")

    def test_events_are_schema_checked(self):
        orch.open_loop(self.root, "demo", "Add a CSV export")
        with self.assertRaises(WfxError):
            orch.append_event(self.root, "demo", "decision", {"outcome": "maybe", "reason": "x", "iteration": 1})
        with self.assertRaises(WfxError):
            orch.append_event(self.root, "demo", "frobnicate", {})

    def test_loop_context(self):
        orch.open_loop(self.root, "demo", "Add a CSV export")
        orch.append_event(self.root, "demo", "decision", {"outcome": "iterate", "reason": "fix it", "iteration": 1})
        orch.append_event(self.root, "demo", "iteration-started", {"iteration": 2, "baseline_plan_revision": 1})
        context = orch.loop_context(orch.read_events(self.root, "demo"))
        self.assertEqual((context["iteration"], context["baseline_plan_revision"], context["decision"]), (2, 1, None))
        orch.append_event(self.root, "demo", "decision", {"outcome": "accept", "reason": "good", "iteration": 2})
        self.assertEqual(orch.loop_context(orch.read_events(self.root, "demo"))["decision"]["data"]["outcome"], "accept")


class RequestTests(TmpCase):
    def setUp(self):
        super().setUp()
        kbfiles.fill(self.root)
        (self.root / "tests").mkdir()
        orch.open_loop(self.root, "demo", "Add a CSV export function with a unit test")
        mb.build_pack(self.root, "demo", query="csv export")

    def build(self, **kwargs):
        optimized = kwargs.pop("optimized", self.optimized())
        return orch.build_request(self.root, "demo", optimized=optimized, author="tester", **kwargs)

    def test_parse_accept(self):
        hint = orch.parse_accept("python -m unittest => exit code 0")
        self.assertEqual(hint["verification"], {"kind": "command", "instruction": "python -m unittest", "expected_result": "exit code 0", "match": {"exit_code": 0}})
        self.assertNotIn("match", orch.parse_accept("app --check => prints OK")["verification"])
        observation = orch.parse_accept("the export button is visible => it shows the label", observation=True)
        self.assertEqual(observation["verification"]["kind"], "observation")
        for bad in ("no arrow", " => x", "x => "):
            with self.assertRaises(WfxError):
                orch.parse_accept(bad)

    def test_the_packet_carries_kb_context_and_real_digests(self):
        number, files, packet = self.build()
        self.assertEqual((number, [p.suffix for p in files]), (1, [".md", ".json"]))
        md = files[0]
        request_artifact = packet["envelope"]["artifacts"][0]
        self.assertEqual((request_artifact["id"], request_artifact["sha256"]), ("REQ", common.sha256_file(md)))
        self.assertEqual([a["id"] for a in packet["envelope"]["artifacts"]], ["REQ", "KB-PACK"])
        for artifact in packet["envelope"]["artifacts"]:
            self.assertEqual(artifact["sha256"], common.sha256_file(self.root / artifact["path"]))
        scope = packet["optimized"]["scope"]
        self.assertIn("SAFE-1: Standard library only.", scope["constraints"])
        self.assertIn("Do not modify the frozen path src/core.py (Memory Bank safety entry)", scope["exclusions"])
        self.assertEqual([h["id"] for h in packet["optimized"]["acceptance_hints"]], ["H1"])
        self.assertTrue(packet["quality"]["passed"])
        prompt = packet["promptizer_prompt"]
        for needle in ("brief.r1.json", request_artifact["sha256"], "KB-PACK = WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.md", "python -m unittest discover -s tests"):
            self.assertIn(needle, prompt)
        self.assertEqual(self.build()[0], 2)

    def test_quality_gate(self):
        cases = {
            "no acceptance": (self.optimized(acceptance_hints=[]), "acceptance"),
            "frozen path": (self.optimized(scope={"allowed_paths": ["src/core.py"]}), "frozen-paths"),
            "short objective": (self.optimized(objective="fix it"), "objective"),
            "bad path": (self.optimized(scope={"allowed_paths": ["../outside"]}), "scope-paths"),
            "secret": (self.optimized(objective="Log in with password: hunter2hunter2 and export"), "no-secrets"),
            "placeholder": (self.optimized(assumptions=["<FILL: later>"]), "placeholders"),
        }
        for name, (optimized, check) in cases.items():
            with self.subTest(name), self.assertRaises(WfxError) as raised:
                self.build(optimized=optimized)
            self.assertIn(check, str(raised.exception))
        with self.assertRaises(WfxError):
            self.build(optimized=self.optimized(blocking_questions=["one?", "two?"]))
        forced = self.build(optimized=self.optimized(acceptance_hints=[]), force=True)[2]
        self.assertFalse(forced["quality"]["passed"])

    def test_a_parent_of_a_frozen_path_is_allowed_with_a_note(self):
        packet = self.build()[2]
        detail = [c["detail"] for c in packet["quality"]["checks"] if c["id"] == "frozen-paths"][0]
        self.assertIn("src contains frozen paths", detail)

    def test_missing_pack_is_flagged_when_a_kb_exists(self):
        shutil.rmtree(self.root / "WORKFLOW_HANDOFFS/demo/context")
        with self.assertRaises(WfxError) as raised:
            self.build()
        self.assertIn("kb-context", str(raised.exception))
        shutil.rmtree(self.root / "memory-bank")
        self.assertTrue(self.build()[2]["quality"]["passed"])

    def test_the_loop_must_be_open(self):
        shutil.rmtree(self.root / "WORKFLOW_HANDOFFS/demo/orchestration")
        with self.assertRaises(WfxError):
            self.build()

    def test_from_seed_builds_a_change_request(self):
        seed_rel = "WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json"
        self.put(seed_rel, seed_document())
        self.put("WORKFLOW_HANDOFFS/demo/plan.r1.approved.json", {})
        for name in ("brief.r1.json", "brief.r2.json"):
            self.put("WORKFLOW_HANDOFFS/demo/" + name, {})
        _, _, packet = orch.build_request(self.root, "demo", optimized={}, author="t", from_seed=seed_rel)
        change = packet["optimized"]["change"]
        self.assertEqual((change["kind"], change["baseline_plan"]["revision"], change["seed"]["path"]), ("fix", 1, seed_rel))
        self.assertEqual(packet["optimized"]["scope"]["allowed_paths"], ["src/exporter.py", "WORKFLOW_HANDOFFS/demo"])
        self.assertEqual([h["id"] for h in packet["optimized"]["acceptance_hints"]], ["CR1", "REG1"])
        self.assertEqual([a["id"] for a in packet["envelope"]["artifacts"]], ["REQ", "SD-SEED", "SD-PLAN", "KB-PACK"])
        self.assertEqual(packet["envelope"]["facts"][0]["id"], "SD-F1")
        self.assertIn("brief.r3.json", packet["promptizer_prompt"])
        self.assertNotIn("brief.r2.json", packet["promptizer_prompt"])
        self.assertIn("kind=fix", packet["promptizer_prompt"])
        self.assertTrue(packet["quality"]["passed"], packet["quality"])

    def test_a_fresh_pack_is_the_context_of_the_change_and_the_old_one_stays_as_history(self):
        seed_rel = "WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json"
        old = common.load_object(mb.latest_pack(self.root, "demo")[1])["envelope"]["artifacts"][0]
        seed = seed_document()
        seed["envelope"]["artifacts"].append(dict(old))
        self.put(seed_rel, seed)
        self.put("WORKFLOW_HANDOFFS/demo/plan.r1.approved.json", {})
        mb.build_pack(self.root, "demo", query="csv quoting")
        _, _, packet = orch.build_request(self.root, "demo", optimized={}, author="t", from_seed=seed_rel)
        artifacts = {item["id"]: item for item in packet["envelope"]["artifacts"]}
        self.assertEqual([item["id"] for item in packet["envelope"]["artifacts"]], ["REQ", "SD-SEED", "SD-PLAN", "SD-KB-PACK", "KB-PACK"])
        self.assertTrue(artifacts["SD-KB-PACK"]["path"].endswith("kb-pack.r1.md"))
        self.assertTrue(artifacts["KB-PACK"]["path"].endswith("kb-pack.r2.md"))
        self.assertIn("`WORKFLOW_HANDOFFS/demo/context/kb-pack.r2.json`", packet["promptizer_prompt"])

    def test_the_pack_of_the_seed_is_not_indexed_twice(self):
        seed_rel = "WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json"
        seed = seed_document()
        seed["envelope"]["artifacts"].append(dict(common.load_object(mb.latest_pack(self.root, "demo")[1])["envelope"]["artifacts"][0]))
        self.put(seed_rel, seed)
        self.put("WORKFLOW_HANDOFFS/demo/plan.r1.approved.json", {})
        _, _, packet = orch.build_request(self.root, "demo", optimized={}, author="t", from_seed=seed_rel)
        self.assertEqual([item["id"] for item in packet["envelope"]["artifacts"]], ["REQ", "SD-SEED", "SD-PLAN", "KB-PACK"])

    def test_the_markdown_twin_is_readable(self):
        text = self.build()[1][0].read_text(encoding="utf-8")
        for needle in ("# Optimized request - task demo (r1, iteration 1)", "## Acceptance hints", "## Original request", "> Add a CSV export function"):
            self.assertIn(needle, text)


class WorkflowStageTests(TmpCase):
    def setUp(self):
        super().setUp()
        self.wf = Path("wf.py")
        self.context = {"iteration": 1, "baseline_plan_revision": 0, "reservations": []}

    def chain(self, plan="plan.r1.approved.json", prompt=1, brief=1):
        base = "WORKFLOW_HANDOFFS/demo/"
        self.put(base + "brief.r%d.json" % brief, {})
        self.put(base + "prompt.r%d.json" % prompt, {"predecessor": {"path": base + "brief.r%d.json" % brief, "revision": brief}})
        self.put(base + plan, {"predecessor": {"path": base + "prompt.r%d.json" % prompt, "revision": prompt}})

    def stage(self, phase=None, change=None, context=None):
        status = {"phase": phase, "change": {"records": change or []}}
        with mock.patch.object(orch.wfbridge, "wf_status", return_value=status):
            return orch.workflow_stage(self.root, "demo", self.wf, context or self.context)

    def test_pipeline_before_a_plan(self):
        self.assertEqual(self.stage("empty")["stage"], "brief-needed")
        self.put("WORKFLOW_HANDOFFS/demo/brief.r1.json", {})
        self.assertEqual(self.stage("brief")["stage"], "prompt-needed")
        self.put("WORKFLOW_HANDOFFS/demo/prompt.r1.json", {})
        self.assertEqual(self.stage("prompt")["stage"], "plan-needed")

    def test_plan_phases_come_from_wf(self):
        self.chain("plan.r1.json")
        self.assertEqual(self.stage("plan-draft")["stage"], "plan-review")
        self.chain("plan.r1.approved.json")
        self.assertEqual(self.stage("executing")["stage"], "execute")
        self.assertEqual(self.stage("approved")["stage"], "execute")
        done = self.stage("done")
        self.assertEqual((done["stage"], done["delivered"]), ("delivered", True))

    def test_a_change_flow_is_seen_even_though_wf_says_done(self):
        self.chain()
        self.put("WORKFLOW_HANDOFFS/demo/brief.r2.json", {})
        self.assertEqual(self.stage("done")["stage"], "change-prompt-needed")
        self.put("WORKFLOW_HANDOFFS/demo/prompt.r2.json", {"predecessor": {"path": "WORKFLOW_HANDOFFS/demo/brief.r2.json", "revision": 2}})
        self.assertEqual(self.stage("done")["stage"], "change-plan-needed")
        self.put("WORKFLOW_HANDOFFS/demo/plan.r2.json", {"predecessor": {"path": "WORKFLOW_HANDOFFS/demo/prompt.r2.json", "revision": 2}})
        self.assertEqual(self.stage("plan-draft")["stage"], "plan-review")

    def test_iteration_two_waits_for_a_new_brief(self):
        self.chain()
        later = {"iteration": 2, "baseline_plan_revision": 1, "reservations": []}
        self.assertEqual(self.stage("done", context=later)["stage"], "change-brief-needed")
        self.chain("plan.r2.approved.json", prompt=2, brief=2)
        self.assertEqual(self.stage("done", context=later)["delivered"], True)

    def test_change_certificate_states(self):
        self.chain()
        record = {"revision": 2, "record": "r", "certificate": None, "verdict": None}
        self.assertEqual(self.stage("done", [record])["stage"], "certify")
        self.assertEqual(self.stage("done", [dict(record, certificate="c", verdict="NOT_CERTIFIED")])["stage"], "certificate-failed")
        reserved = dict(record, certificate="c", verdict="CERTIFIED_WITH_RESERVATIONS")
        self.assertEqual(self.stage("done", [reserved])["stage"], "reservations")
        accepted = dict(self.context, reservations=[{"type": "reservations-accepted"}])
        self.assertTrue(self.stage("done", [reserved], accepted)["delivered"])
        self.assertTrue(self.stage("done", [dict(record, certificate="c", verdict="CERTIFIED")])["delivered"])

    def test_texts_for_the_change_flow_roles(self):
        self.chain()
        self.put("WORKFLOW_HANDOFFS/demo/brief.r2.json", {"task_id": "demo", "handoff_id": "demo.brief.r2", "revision": 2})
        action = orch._workflow_action(self.root, "demo", None, "change-prompt-needed", {}, self.context, self.root / "WORKFLOW_HANDOFFS/demo")
        self.assertEqual(action["worker"], "Prompter")
        self.assertIn("skills/change-assurance/SKILL.md", action["prompt"])
        self.assertIn("Artifact: WORKFLOW_HANDOFFS/demo/brief.r2.json | task_id=demo | handoff_id=demo.brief.r2 | revision=2", action["prompt"])
        self.put("WORKFLOW_HANDOFFS/demo/prompt.r2.json", {"task_id": "demo", "handoff_id": "demo.prompt.r2", "revision": 2})
        action = orch._workflow_action(self.root, "demo", None, "change-plan-needed", {}, self.context, self.root / "WORKFLOW_HANDOFFS/demo")
        self.assertEqual(action["worker"], "Planner")
        self.assertIn("change-record", action["prompt"])
        self.assertIn("Never approve", action["prompt"])
        action = orch._workflow_action(self.root, "demo", None, "reservations", {}, self.context, self.root / "WORKFLOW_HANDOFFS/demo")
        self.assertEqual(action["worker"], "HUMAN")
        self.assertIn("accept-reservations", action["commands"][0])


def shared_delivered():
    if "project" not in SHARED:
        project = fx.Project()
        try:
            project.deliver("demo")
            status = wfbridge.wf_status(project.root, wfbridge.find_wf(project.root), "demo")
        except BaseException:
            project.cleanup()
            raise
        SHARED["project"], SHARED["status"] = project, status
    return SHARED["project"], SHARED["status"]


SHARED = {}


def tearDownModule():
    project = SHARED.pop("project", None)
    if project is not None:
        project.cleanup()


@fx.requires_wf
class LoopCase(unittest.TestCase):
    """A delivered task in a scratch copy, with the slow wf calls replaced by results captured from the real tool."""

    def setUp(self):
        base, self.status = shared_delivered()
        self.tmp = Path(tempfile.mkdtemp(prefix="wfx-loop-"))
        self.root = self.tmp / "proj with space"
        shutil.copytree(base.root, self.root)
        self.wf = wfbridge.find_wf(self.root)
        for name, replacement in (("wf_status", lambda root, wf, slug: copy.deepcopy(self.status)), ("wf_validate", lambda *a, **k: (True, []))):
            patcher = mock.patch.object(wfbridge, name, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)
        orch.open_loop(self.root, "demo", "Add a CSV export function with a unit test")
        orch.build_request(self.root, "demo", optimized={
            "objective": "Add a to_csv function to src/exporter.py", "scope": {"allowed_paths": ["src", "tests"]},
            "acceptance_hints": [orch.parse_accept("python -m unittest discover -s tests => exit code 0")]}, author="t")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def state(self):
        return orch.derive_state(self.root, "demo", self.wf)

    def next(self):
        return orch.next_action(self.root, "demo", self.wf)

    def review(self, verdict="CHANGES_REQUESTED", findings=None, iteration=1, revision=1, **extra):
        number, files, dossier = reflect.latest_dossier(self.root, "demo")
        rel = common.rel_posix(files, self.root)
        findings = [{"id": "F1", "severity": "major", "category": "correctness", "title": "to_csv does not quote values", "description": "d", "status": "open",
                     "location": {"path": "src/exporter.py"}, "criterion_refs": ["AC1"], "evidence": "read the code", "change_kind": "fix"}] if findings is None else findings
        data = {
            "kind": "review", "version": "1.0", "review_id": "demo.review.r%d" % revision, "task_id": "demo", "revision": revision, "iteration": iteration,
            "lens": "general", "mode": "delivery", "created_at": common.utc_now(), "reviewer": "Evaluator",
            "dossier": {"path": rel, "sha256": common.sha256_file(files), "source_digest": dossier["source_digest"]}, "verdict": verdict, "summary": "s",
            "criteria_assessment": [{"criterion_ref": c["id"], "status": "MET", "basis": "both", "note": "ok"} for c in dossier["criteria"]],
            "findings": findings, "test_assessment": {"adequacy": "adequate", "notes": "", "gaps": []}, "kb_learnings": [], "limits": [],
        }
        data.update(extra)
        path = self.root / ("WORKFLOW_HANDOFFS/demo/reflection/review.r%d.json" % revision)
        path.write_text(json.dumps(data), encoding="utf-8")


class PhaseTests(LoopCase):
    def test_walk_through_the_evaluation_loop(self):
        self.assertEqual((self.state()["phase"], self.state()["stage"]), ("evaluate", "dossier"))
        self.assertEqual(self.next()["worker"], "Evaluator")
        self.assertIn("reflect dossier demo", self.next()["commands"][0])
        reflect.build_dossier(self.root, "demo", self.wf)
        self.assertEqual((self.state()["phase"], self.state()["stage"]), ("evaluate", "review"))
        self.review()
        state = self.state()
        self.assertEqual((state["phase"], state["stage"], state["gate"]["recommendation"]), ("decide", "ITERATE", "ITERATE"))
        action = self.next()
        self.assertEqual(action["worker"], "HUMAN")
        self.assertEqual(len(action["commands"]), 4)
        with self.assertRaises(WfxError):  # the gate recommends ITERATE
            orch.decide(self.root, "demo", self.wf, "accept", "looks fine to me")
        orch.decide(self.root, "demo", self.wf, "accept", "I accept the risk", override=True, actor="ann")
        decision = orch.read_events(self.root, "demo")[-1]
        self.assertTrue(decision["data"]["override"])
        with self.assertRaises(WfxError):  # already decided
            orch.decide(self.root, "demo", self.wf, "stop", "no")

    def test_iterate_needs_the_seed_then_starts_the_next_iteration(self):
        reflect.build_dossier(self.root, "demo", self.wf)
        self.review()
        orch.decide(self.root, "demo", self.wf, "iterate", "fix the quoting")
        self.assertEqual((self.state()["phase"], self.next()["worker"]), ("improve", "Optimizer"))
        with self.assertRaises(WfxError):
            orch.start_iteration(self.root, "demo", self.wf)
        reflect.make_seed(self.root, "demo", self.wf)
        state = self.state()
        self.assertEqual((state["phase"], state["artifacts"]["seed"]), ("next-iteration", "WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json"))
        event = orch.start_iteration(self.root, "demo", self.wf, actor="ann")
        self.assertEqual((event["data"]["iteration"], event["data"]["baseline_plan_revision"]), (2, 1))
        self.assertEqual(self.state()["iteration"], 2)
        self.assertEqual(self.state()["phase"], "optimize")
        self.assertIn("--from-seed WORKFLOW_HANDOFFS/demo/reflection/change-seed.r1.json", self.next()["commands"][0])

    def test_accept_goes_through_the_memory_bank_update_then_close(self):
        kbfiles.fill(self.root)
        mb.build_pack(self.root, "demo", query="csv")  # fresh pack for this iteration
        reflect.build_dossier(self.root, "demo", self.wf)
        self.review("APPROVE", findings=[], kb_learnings=[{"id": "L1", "type": "lesson", "statement": "Quote delimiters"}])
        orch.decide(self.root, "demo", self.wf, "accept", "all criteria met")
        state = self.state()
        self.assertEqual((state["phase"], state["stage"]), ("memory-update", "propose"))
        self.assertEqual(self.next()["worker"], "Memory Keeper")
        reflect.make_learning_proposal(self.root, "demo", "memory-bank")
        self.assertEqual((self.state()["stage"], self.next()["worker"]), ("approve", "HUMAN"))
        with self.assertRaises(WfxError):  # cannot close as accepted before the update is resolved
            orch.close_loop(self.root, "demo", self.wf, "accepted", "done")
        orch.close_loop(self.root, "demo", self.wf, "accepted", "closed without the update", skip_memory=True)
        self.assertEqual(self.state()["phase"], "closed")
        self.assertEqual(self.next()["worker"], "none")
        events = [e["type"] for e in orch.read_events(self.root, "demo")]
        self.assertEqual(events[-2:], ["kb-update", "loop-closed"])
        with self.assertRaises(WfxError):
            orch.close_loop(self.root, "demo", self.wf, "stopped", "again")

    def test_accept_without_learnings_closes_directly(self):
        reflect.build_dossier(self.root, "demo", self.wf)
        self.review("APPROVE", findings=[])
        orch.decide(self.root, "demo", self.wf, "accept", "all criteria met")
        self.assertEqual((self.state()["phase"], self.state()["stage"]), ("close", "accept"))
        self.assertIn("--outcome accepted", self.next()["commands"][0])
        orch.close_loop(self.root, "demo", self.wf, "accepted", "delivered")

    def test_reservations_must_be_accepted_explicitly(self):
        reflect.build_dossier(self.root, "demo", self.wf)
        self.review("APPROVE_WITH_RESERVATIONS", findings=[{"id": "F2", "severity": "minor", "category": "docs", "title": "Docstring missing", "description": "d", "status": "open"}])
        self.assertEqual(self.state()["gate"]["recommendation"], "ACCEPT_WITH_RESERVATIONS")
        self.assertIn("--accept-reservations", self.next()["commands"][0])
        with self.assertRaises(WfxError):
            orch.decide(self.root, "demo", self.wf, "accept", "fine")
        orch.decide(self.root, "demo", self.wf, "accept", "fine for now", accept_reservations=True)
        self.assertEqual([e["type"] for e in orch.read_events(self.root, "demo")][-2:], ["decision", "reservations-accepted"])

    def test_decision_input_is_checked(self):
        reflect.build_dossier(self.root, "demo", self.wf)
        self.review()
        for outcome, reason in (("explode", "valid reason"), ("stop", "x")):
            with self.assertRaises(WfxError):
                orch.decide(self.root, "demo", self.wf, outcome, reason)
        orch.decide(self.root, "demo", self.wf, "escalate", "needs the architect")
        self.assertEqual((self.state()["phase"], self.state()["stage"]), ("close", "escalate"))
        self.assertIn("--outcome escalated", self.next()["commands"][0])

    def test_a_changed_delivery_sends_the_loop_back_to_the_evaluator(self):
        reflect.build_dossier(self.root, "demo", self.wf)
        self.review("APPROVE", findings=[])
        self.assertEqual(self.state()["phase"], "decide")
        (self.root / "src/exporter.py").write_text("def to_csv(values):\n    return ''\n", encoding="utf-8")
        self.assertEqual((self.state()["phase"], self.state()["stage"]), ("evaluate", "dossier"))

    def test_pack_drift_is_reported_as_a_warning(self):
        kbfiles.fill(self.root)
        mb.build_pack(self.root, "demo")
        (self.root / "memory-bank" / "architecture.md").write_text((self.root / "memory-bank" / "architecture.md").read_text(encoding="utf-8") + "\n- [ARCH-3] x\n", encoding="utf-8")
        self.assertTrue(any("changed after the pack was frozen" in w for w in self.state()["warnings"]))

    def test_pack_drift_is_silent_once_the_outcome_is_decided(self):
        kbfiles.fill(self.root)
        mb.build_pack(self.root, "demo")
        reflect.build_dossier(self.root, "demo", self.wf)
        self.review("APPROVE", findings=[])
        orch.decide(self.root, "demo", self.wf, "accept", "all criteria met")
        architecture = self.root / "memory-bank" / "architecture.md"
        architecture.write_text(architecture.read_text(encoding="utf-8") + "\n- [ARCH-3] x\n", encoding="utf-8")
        state = self.state()
        self.assertEqual((state["phase"], state["warnings"]), ("close", []))

    def test_phases_before_the_workflow(self):
        project = self.tmp / "fresh"
        (project / "WORKFLOW_HANDOFFS").mkdir(parents=True)
        self.assertEqual(orch.derive_state(project, "demo", None)["phase"], "not-started")
        self.assertEqual(orch.next_action(project, "demo", None)["worker"], "HUMAN")
        orch.open_loop(project, "demo", "Add a CSV export")
        self.assertEqual(orch.derive_state(project, "demo", None)["phase"], "optimize")
        kbfiles.fill(project)
        self.assertEqual(orch.derive_state(project, "demo", None)["phase"], "context")
        action = orch.next_action(project, "demo", None)
        self.assertEqual(action["worker"], "Memory Keeper")
        self.assertIn('mb pack demo --query "Add a CSV export"', action["commands"][0])
        mb.build_pack(project, "demo", query="csv")
        self.assertEqual(orch.derive_state(project, "demo", None)["phase"], "optimize")
        orch.build_request(project, "demo", optimized={"objective": "Add a to_csv function", "scope": {"allowed_paths": ["src"]},
                                                       "acceptance_hints": [orch.parse_accept("true => exit code 0")]}, author="t")
        state = orch.derive_state(project, "demo", None)
        self.assertEqual((state["phase"], state["stage"]), ("workflow", "brief-needed"))
        self.assertEqual(orch.next_action(project, "demo", None)["worker"], "Promptizer")


if __name__ == "__main__":
    unittest.main()
