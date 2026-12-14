import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kbfiles  # noqa: E402
from wfxlib import common, mb, mb_ops  # noqa: E402
from wfxlib.common import WfxError  # noqa: E402

PROGRESS_OP = {"op": "append_section", "file": "progress.md", "heading": "Done", "text": "- CSV export delivered (demo)."}
LESSON_OP = {"op": "append_section", "file": "conventions.md", "heading": "Lessons learned", "text": "- [CONV-3] Quote delimiters (demo)"}


class OpsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wfx-ops-"))
        self.root = self.tmp / "p"
        (self.root / "src").mkdir(parents=True)
        self.kb_dir = kbfiles.fill(self.root)
        self.slug = "demo"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def propose(self, ops, **kwargs):
        return mb_ops.propose(self.root, self.slug, ops, rationale="because", author="tester", **kwargs)

    def approve(self, path):
        document = common.load_object(path)
        return mb_ops.approve(path, approver="human", statement="ok", confirm=mb_ops.proposal_digest(document)[:8], source_ref=None)

    def text(self, rel):
        return (self.kb_dir / rel).read_text(encoding="utf-8")


class ProposeTests(OpsCase):
    def test_propose_records_the_file_version_each_operation_was_written_against(self):
        number, path, document = self.propose([PROGRESS_OP, LESSON_OP])
        self.assertEqual((number, document["proposal_id"], document["approval"]["status"]), (1, "demo.kbp1", "pending"))
        self.assertEqual(path.name, "kb-proposal.p1.json")
        expected = common.normalized_sha256_file(self.kb_dir / "progress.md")
        self.assertEqual(document["ops"][0]["expect_sha256"], expected)
        second = self.propose([PROGRESS_OP])
        self.assertEqual(second[0], 2)

    def test_origin_and_evidence_are_hashed(self):
        (self.root / "WORKFLOW_HANDOFFS" / "demo").mkdir(parents=True)
        evidence = self.root / "WORKFLOW_HANDOFFS" / "demo" / "ev.json"
        evidence.write_text("{}")
        _, _, document = self.propose([PROGRESS_OP], origin=("review", "WORKFLOW_HANDOFFS/demo/ev.json"), evidence=["WORKFLOW_HANDOFFS/demo/ev.json"])
        self.assertEqual(document["origin"]["sha256"], common.sha256_file(evidence))
        self.assertEqual(document["evidence"][0]["sha256"], common.sha256_file(evidence))
        with self.assertRaises(WfxError):
            self.propose([PROGRESS_OP], evidence=["WORKFLOW_HANDOFFS/demo/missing.json"])

    def test_operations_that_cannot_apply_are_refused_up_front(self):
        bad = {
            "missing heading": {"op": "append_section", "file": "progress.md", "heading": "Nope", "text": "x"},
            "missing file": {"op": "append_section", "file": "nope.md", "heading": "Done", "text": "x"},
            "reserved file": {"op": "append_section", "file": "00-index.md", "heading": "x", "text": "x"},
            "history folder": {"op": "add_file", "file": ".history/x.md", "content": "---\nid: x\n---\n"},
            "existing id": {"op": "add_file", "file": "decisions/ADR-0002-x.md", "content": "---\nid: adr-0001\ntitle: T\nkind: decision\nsummary: s\nupdated: 2026-01-01\n---\n# T\n"},
            "no front matter": {"op": "add_file", "file": "topic.md", "content": "# T\n"},
            "fact id reused": {"op": "append_section", "file": "glossary.md", "heading": "Terms", "text": "- [ARCH-1] reused"},
            "secret": {"op": "append_section", "file": "progress.md", "heading": "Done", "text": "- password: hunter2hunter2"},
            "bad schema": {"op": "frobnicate", "file": "progress.md"},
        }
        for name, op in bad.items():
            with self.subTest(name), self.assertRaises(WfxError):
                self.propose([op])
        self.assertFalse((self.root / "WORKFLOW_HANDOFFS").exists())

    def test_add_file_creates_a_new_entry_that_lints(self):
        content = mb_ops.adr_content(2, "Quote every delimiter in CSV output")
        _, path, _ = self.propose([{"op": "add_file", "file": "decisions/ADR-0002-quote.md", "content": content}])
        applied = mb_ops.apply_proposal(self.root, self.approve(path) and path, apply=True)
        self.assertIn("decisions/ADR-0002-quote.md", applied["created"])
        kb = mb.load_kb(self.root)
        entry = kb.get("adr-0002")
        self.assertEqual((entry.kind, entry.status), ("decision", "proposed"))
        self.assertEqual([fact.id for fact in entry.facts], ["ADR2-1"])
        self.assertEqual(mb.lint_kb(kb)[0], [])


class ApprovalTests(OpsCase):
    def test_the_approver_reads_the_whole_operation(self):
        content = mb_ops.adr_content(2, "Quote every delimiter in CSV output")
        _, _, document = self.propose([PROGRESS_OP, {"op": "add_file", "file": "decisions/ADR-0002-quote.md", "content": content}])
        text = mb_ops.review_text(document)
        self.assertIn("  1. append_section progress.md > Done\n     | - CSV export delivered (demo).", text)
        self.assertIn("  2. add_file decisions/ADR-0002-quote.md\n     | ---\n     | id: adr-0002", text)
        self.assertIn("# Decision Record: Quote every delimiter in CSV output", text)
        self.assertTrue(text.endswith("Digest: " + mb_ops.proposal_digest(document)))
        long_op = dict(PROGRESS_OP, text="\n".join("- line %d" % n for n in range(mb_ops.MAX_REVIEW_LINES + 5)))
        _, _, long_document = self.propose([long_op])
        long_text = mb_ops.review_text(long_document)
        self.assertIn("| ... 5 more line(s): read them in the proposal file before approving", long_text)
        self.assertNotIn("- line %d" % (mb_ops.MAX_REVIEW_LINES + 1), long_text)

    def test_approval_is_bound_to_the_digest(self):
        _, path, document = self.propose([PROGRESS_OP])
        digest = mb_ops.proposal_digest(document)
        with self.assertRaises(WfxError):
            mb_ops.approve(path, approver="h", statement="ok", confirm="deadbeef", source_ref=None)
        with self.assertRaises(WfxError):
            mb_ops.approve(path, approver="h", statement="  ", confirm=digest[:8], source_ref=None)
        with mock.patch.object(sys.stdin, "isatty", return_value=False), self.assertRaises(WfxError):
            mb_ops.approve(path, approver="h", statement="ok", confirm=None, source_ref=None)
        approved = mb_ops.approve(path, approver="h", statement="reviewed", confirm=digest[:8], source_ref="ticket-7")
        data = common.load_object(approved)
        self.assertEqual(approved.name, "kb-proposal.p1.approved.json")
        self.assertEqual(data["approval"]["evidence"]["approved_sha256"], digest)
        self.assertEqual(data["approval"]["evidence"]["source_ref"], "ticket-7")
        with self.assertRaises(WfxError):  # create-only: a second approval never overwrites
            mb_ops.approve(path, approver="h", statement="again", confirm=digest[:8], source_ref=None)
        with self.assertRaises(WfxError):
            mb_ops.approve(approved, approver="h", statement="x", confirm=digest[:8], source_ref=None)

    def test_a_changed_snapshot_is_detected(self):
        _, path, _ = self.propose([PROGRESS_OP])
        approved = self.approve(path)
        data = common.load_object(approved)
        data["ops"][0]["text"] = "- something else entirely"
        approved.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(WfxError) as raised:
            mb_ops.verify_approved(approved)
        self.assertIn("digest", str(raised.exception))
        with self.assertRaises(WfxError):
            mb_ops.apply_proposal(self.root, approved, apply=True)

    def test_unapproved_proposal_cannot_be_applied(self):
        _, path, _ = self.propose([PROGRESS_OP])
        with self.assertRaises(WfxError):
            mb_ops.apply_proposal(self.root, path, apply=True)


class ApplyTests(OpsCase):
    def approved(self, ops):
        _, path, _ = self.propose(ops)
        return self.approve(path)

    def test_dry_run_changes_nothing(self):
        approved = self.approved([PROGRESS_OP])
        before = self.text("progress.md")
        result = mb_ops.apply_proposal(self.root, approved)
        self.assertFalse(result["applied"])
        self.assertIn("+- CSV export delivered (demo).", result["diff"])
        self.assertEqual(self.text("progress.md"), before)

    def test_apply_writes_backup_index_and_record_and_is_not_repeatable(self):
        approved = self.approved([PROGRESS_OP, LESSON_OP])
        before = (self.kb_dir / "progress.md").read_bytes()
        result = mb_ops.apply_proposal(self.root, approved, apply=True, applied_by="keeper")
        self.assertTrue(result["applied"])
        self.assertIn("- CSV export delivered (demo).", self.text("progress.md"))
        self.assertIn("[CONV-3] Quote delimiters (demo)", self.text("conventions.md"))
        self.assertIn("updated: %s" % common.today(), self.text("progress.md"))
        self.assertEqual((self.kb_dir / ".history" / "demo.kbp1" / "progress.md").read_bytes(), before)
        record = common.load_object(self.root / result["record"])
        self.assertEqual(record["applied_by"], "keeper")
        self.assertEqual({item["path"] for item in record["files"]}, {"memory-bank/progress.md", "memory-bank/conventions.md"})
        kb = mb.load_kb(self.root)
        self.assertEqual(mb.lint_kb(kb), ([], []))
        self.assertEqual(record["index_digest"], mb.build_index(kb)["digest"])
        with self.assertRaises(WfxError):
            mb_ops.apply_proposal(self.root, approved, apply=True)
        self.assertEqual([item["state"] for item in mb_ops.proposal_states(self.root, "demo")], ["applied"])

    def test_a_file_changed_after_the_proposal_blocks_apply_unless_rebased(self):
        approved = self.approved([PROGRESS_OP])
        (self.kb_dir / "progress.md").write_text(self.text("progress.md") + "\n- someone else wrote this\n", encoding="utf-8")
        with self.assertRaises(WfxError) as raised:
            mb_ops.apply_proposal(self.root, approved, apply=True)
        self.assertIn("changed since the proposal", str(raised.exception))
        mb_ops.apply_proposal(self.root, approved, apply=True, rebase=True)
        self.assertIn("someone else wrote this", self.text("progress.md"))
        self.assertIn("CSV export delivered", self.text("progress.md"))

    def test_a_failing_result_is_rolled_back(self):
        approved = self.approved([PROGRESS_OP])
        before = (self.kb_dir / "progress.md").read_bytes()
        with mock.patch.object(mb, "lint_kb", side_effect=[([], []), (["boom: result does not lint"], [])]):
            with self.assertRaises(WfxError):
                mb_ops.apply_proposal(self.root, approved, apply=True)
        self.assertEqual((self.kb_dir / "progress.md").read_bytes(), before)
        self.assertEqual(mb_ops.proposal_states(self.root, "demo")[0]["state"], "approved")

    def test_crlf_files_stay_crlf(self):
        path = self.kb_dir / "progress.md"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        approved = self.approved([PROGRESS_OP])
        mb_ops.apply_proposal(self.root, approved, apply=True)
        data = path.read_bytes()
        self.assertIn(b"CSV export delivered", data)
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))

    def test_replace_section_and_set_field(self):
        ops = [
            {"op": "replace_section", "file": "active-context.md", "heading": "Current focus", "text": "- Quote CSV values."},
            {"op": "set_field", "file": "decisions/ADR-0001-csv-delimiter.md", "field": "status", "value": "superseded"},
        ]
        mb_ops.apply_proposal(self.root, self.approved(ops), apply=True)
        self.assertIn("## Current focus\n\n- Quote CSV values.\n\n## Open questions", self.text("active-context.md"))
        self.assertEqual(mb.load_kb(self.root).get("adr-0001").status, "superseded")


class LearningTests(OpsCase):
    def learnings(self, *items):
        return [dict(id="L%d" % n, **item) for n, item in enumerate(items, 1)]

    def test_mapping_allocates_fact_ids_and_adr_numbers(self):
        kb = mb.load_kb(self.root)
        items = self.learnings(
            {"type": "lesson", "statement": "Quote delimiters"}, {"type": "lesson", "statement": "Escape quotes"},
            {"type": "constraint", "statement": "No network in tests"}, {"type": "progress", "statement": "CSV export delivered"},
            {"type": "decision", "statement": "Use RFC 4180"}, {"type": "decision", "statement": "Use UTF-8 output"},
            {"type": "issue", "statement": "Large files are slow"}, {"type": "context", "statement": "Next: JSON export"})
        ops, notes = mb_ops.ops_from_learnings(kb, items, "demo")
        self.assertEqual(notes, [])
        texts = [op.get("text", "") for op in ops if op["op"] == "append_section"]
        self.assertIn("- [CONV-3] Quote delimiters (demo)", texts)
        self.assertIn("- [CONV-4] Escape quotes (demo)", texts)
        self.assertIn("- [SAFE-3] No network in tests (demo)", texts)
        self.assertIn("- CSV export delivered (demo)", texts)
        files = [op["file"] for op in ops if op["op"] == "add_file"]
        self.assertEqual(files, ["decisions/ADR-0002-use-rfc-4180.md", "decisions/ADR-0003-use-utf-8-output.md"])
        plan = mb_ops.plan_ops(kb, ops)
        self.assertEqual(plan.errors, [])

    def test_missing_section_is_skipped_with_a_note(self):
        self.edit_conventions = (self.kb_dir / "conventions.md")
        self.edit_conventions.write_text(self.edit_conventions.read_text(encoding="utf-8").replace("## Lessons learned", "## Other"), encoding="utf-8")
        ops, notes = mb_ops.ops_from_learnings(mb.load_kb(self.root), self.learnings({"type": "lesson", "statement": "Quote delimiters"}), "demo")
        self.assertEqual(ops, [])
        self.assertIn("no 'Lessons learned' section", notes[0])

    def test_adr_template_renders_a_valid_entry(self):
        text = mb_ops.adr_content(7, "Adopt: a new rule [now].")
        meta, body, _ = mb_ops.kbtext.split_front_matter(text)
        self.assertEqual((meta["id"], meta["status"], meta["title"]), ("adr-0007", "proposed", "Adopt: a new rule [now]"))
        self.assertIn("# Decision Record: Adopt: a new rule [now]", text)
        self.assertEqual(mb_ops.slugify("Use RFC 4180 -- quoting!"), "use-rfc-4180-quoting")

    def test_slugs_are_cut_at_a_word_boundary(self):
        self.assertEqual(mb_ops.slugify("Use RFC 4180 quoting for every CSV output of the project"), "use-rfc-4180-quoting-for-every-csv")
        self.assertEqual(mb_ops.slugify("x" * 60), "x" * 40)
        self.assertEqual(mb_ops.slugify("???"), "decision")


if __name__ == "__main__":
    unittest.main()
