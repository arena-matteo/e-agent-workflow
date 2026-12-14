import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kbfiles  # noqa: E402
import wfx  # noqa: E402
from wfxlib import common, contracts, mb  # noqa: E402

EVENT = {"kind": "loop-event", "version": "1.0", "task_id": "demo", "seq": 1, "at": "2026-12-11T10:00:00Z", "actor": "ann", "type": "note", "data": {}}


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = wfx.main(list(args))
        except SystemExit as exit_:
            code = exit_.code
    return code, out.getvalue(), err.getvalue()


class ContractTests(unittest.TestCase):
    def test_wf_is_looked_up_in_the_project_next_to_wfx_and_next_to_the_suite(self):
        from wfxlib import wfbridge
        tmp = Path(tempfile.mkdtemp(prefix="wfx-find-"))
        try:
            candidates = wfbridge._candidates(tmp)
            self.assertIn(tmp.resolve() / "skills" / "agent-workflow" / "wf.py", candidates)
            self.assertIn(tmp.resolve() / ".github" / "skills" / "agent-workflow" / "wf.py", candidates)
            self.assertIn(Path(wfbridge.__file__).resolve().parents[2] / "agent-workflow" / "wf.py", candidates)
            (tmp / ".agent-workflow").mkdir()
            (tmp / ".agent-workflow" / "install.json").write_text(json.dumps({"layout": {"skills": "tools/skills"}}), encoding="utf-8")
            self.assertEqual(wfbridge._candidates(tmp)[0], tmp.resolve() / "tools/skills" / "agent-workflow" / "wf.py")
            with self.assertRaises(common.WfxError):
                wfbridge.find_wf(tmp, str(tmp / "nope" / "wf.py"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_every_schema_is_a_valid_json_schema(self):
        for kind in contracts.KINDS:
            with self.subTest(kind):
                contracts.Draft202012Validator.check_schema(contracts.load_schema(kind))

    def test_unknown_kind_and_garbage(self):
        self.assertTrue(contracts.schema_errors({"kind": "nope"}))
        self.assertTrue(contracts.schema_errors([1, 2]))
        with self.assertRaises(common.WfxError):
            contracts.load_schema("nope")

    def test_loop_event_rules(self):
        self.assertEqual(contracts.schema_errors(EVENT), [])
        bad = dict(EVENT, type="decision", data={"outcome": "maybe", "reason": "x", "iteration": 1})
        self.assertTrue(contracts.schema_errors(bad))
        self.assertTrue(contracts.schema_errors(dict(EVENT, extra=1)))
        self.assertTrue(contracts.schema_errors(dict(EVENT, seq=0)))
        self.assertTrue(contracts.schema_errors(dict(EVENT, type="loop-opened", data={})))
        with self.assertRaises(common.WfxError):
            contracts.require_valid(bad, "loop-event")

    def test_review_is_strict(self):
        errors = contracts.schema_errors({"kind": "review", "version": "1.0"})
        self.assertTrue(any("required" in e for e in errors))

    def test_proposal_operations_are_closed(self):
        document = {
            "kind": "kb-proposal", "version": "1.0", "proposal_id": "d.kbp1", "task_id": "d", "revision": 1, "created_at": "2026-12-11T10:00:00Z",
            "author": "a", "rationale": "r", "origin": None, "evidence": [], "approval": {"status": "pending", "evidence": None},
            "ops": [{"op": "append_section", "file": "progress.md", "heading": "Done", "text": "x"}],
        }
        self.assertEqual(contracts.schema_errors(document), [])
        for op in ({"op": "delete", "file": "progress.md"}, {"op": "append_section", "file": "../x.md", "heading": "h", "text": "t"},
                   {"op": "append_section", "file": "x.txt", "heading": "h", "text": "t"}, {"op": "add_file", "file": "a.md"}):
            self.assertTrue(contracts.schema_errors(dict(document, ops=[op])), op)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wfx-cli-"))
        self.root = self.tmp / "p"
        self.root.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_help_and_no_arguments(self):
        code, out, _ = run("--help")
        self.assertEqual(code, 0)
        for word in ("mb", "reflect", "orch", "doctor", "validate"):
            self.assertIn(word, out)
        code, out, _ = run()
        self.assertEqual(code, 2)
        self.assertIn("usage: wfx", out)

    def test_errors_are_blocked_not_tracebacks(self):
        code, out, err = run("mb", "lint", "--root", str(self.root))
        self.assertEqual(code, 2)
        self.assertIn("BLOCKED: Memory Bank folder not found", err)
        code, _, err = run("orch", "status", "../evil", "--root", str(self.root))
        self.assertEqual(code, 2)
        self.assertIn("invalid task slug", err)

    def test_memory_bank_commands(self):
        root = str(self.root)
        code, out, _ = run("mb", "init", "--root", root, "--project-name", "Demo")
        self.assertEqual(code, 0)
        self.assertIn("created 9 file(s)", out)
        code, out, _ = run("mb", "lint", "--root", root, "--json")
        payload = json.loads(out)
        self.assertEqual((code, payload["entries"], payload["errors"]), (0, 9, []))
        code, _, _ = run("mb", "lint", "--root", root, "--strict")
        self.assertEqual(code, 1)  # the unfilled placeholders are warnings, errors under --strict
        code, out, _ = run("mb", "index", "--root", root)
        self.assertIn("already current", out)
        code, out, _ = run("mb", "context", "--root", root)
        self.assertEqual(code, 0)
        self.assertIn("Dry run", out)
        self.assertFalse((self.root / "project-context.md").exists())
        code, out, _ = run("mb", "pack", "demo", "--root", root, "--query", "anything")
        self.assertEqual(code, 0)
        self.assertIn("kb-pack.r1.md", out)
        code, out, _ = run("mb", "drift", "demo", "--root", root)
        self.assertEqual(code, 0)
        self.assertIn("current", out)

    def test_validate_checks_digests_of_what_a_sidecar_indexes(self):
        kbfiles.fill(self.root)
        root = str(self.root)
        run("mb", "pack", "demo", "--root", root, "--query", "csv")
        json_rel = "WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.json"
        code, out, _ = run("validate", json_rel, "--root", root)
        self.assertEqual(code, 0)
        self.assertIn("VALID", out)
        pack = self.root / "WORKFLOW_HANDOFFS/demo/context/kb-pack.r1.md"
        pack.write_text(pack.read_text(encoding="utf-8") + "\ntampered\n", encoding="utf-8")
        code, out, _ = run("validate", json_rel, "--root", root)
        self.assertEqual(code, 1)
        self.assertIn("changed after the pack was written", out)
        broken = self.root / "broken.json"
        broken.write_text(json.dumps(EVENT | {"seq": "x"}), encoding="utf-8")
        code, out, _ = run("validate", "broken.json", "--root", root)
        self.assertEqual(code, 1)
        self.assertIn("INVALID", out)

    def test_orch_init_without_a_memory_bank_and_status_json(self):
        root = str(self.root)
        (self.root / "request.txt").write_text("Add a CSV export\nwith a unit test\n", encoding="utf-8")
        code, out, _ = run("orch", "init", "demo", "--root", root, "--request-file", "request.txt")
        self.assertEqual(code, 0)
        self.assertIn("No Memory Bank", out)
        code, out, _ = run("orch", "status", "demo", "--root", root, "--json")
        state = json.loads(out)
        self.assertEqual((code, state["phase"], state["iteration"]), (0, "optimize", 1))
        code, out, _ = run("orch", "next", "demo", "--root", root, "--json")
        self.assertEqual(json.loads(out)["worker"], "Orchestrator")
        code, out, _ = run("orch", "optimize", "demo", "--root", root, "--objective", "Add a to_csv function to src/exporter.py",
                           "--allow", "src", "--accept", "python -m unittest => exit code 0", "--task-class", "small_change")
        self.assertEqual(code, 0)
        self.assertIn("quality passed", out)
        self.assertIn("Paste-ready prompt for the Promptizer", out)
        code, _, err = run("orch", "optimize", "demo", "--root", root, "--objective", "Add a to_csv function to src/exporter.py", "--allow", "src")
        self.assertEqual(code, 2)
        self.assertIn("acceptance", err)
        code, _, err = run("orch", "init", "demo", "--root", root, "--request", "again")
        self.assertEqual(code, 2)
        self.assertIn("already open", err)

    def test_a_missing_command_module_does_not_break_the_cli(self):
        with mock.patch.object(wfx, "COMMAND_MODULES", ("wfxlib.not_shipped", "wfxlib.cmd_core")):
            code, out, err = run("doctor", "--root", str(self.root))
        self.assertIn(code, (0, 1))
        self.assertNotIn("WARNING", err)
        self.assertIn("contracts", out)

    def test_a_broken_command_module_is_reported_and_skipped(self):
        real = wfx.importlib.import_module

        def fake(name, *args, **kwargs):
            if name == "wfxlib.cmd_broken":
                raise RuntimeError("boom")
            return real(name, *args, **kwargs)

        with mock.patch.object(wfx.importlib, "import_module", side_effect=fake):
            with mock.patch.object(wfx, "COMMAND_MODULES", ("wfxlib.cmd_broken", "wfxlib.cmd_core")):
                code, out, err = run("doctor", "--root", str(self.root))
        self.assertIn("command module wfxlib.cmd_broken is unavailable: RuntimeError: boom", err)
        self.assertIn("contracts", out)

    def test_doctor_reports_the_environment(self):
        code, out, _ = run("doctor", "--root", str(self.root))
        self.assertEqual(code, 0)
        for needle in ("python", "jsonschema", "contracts", "agent-workflow"):
            self.assertIn(needle, out)


if __name__ == "__main__":
    unittest.main()
