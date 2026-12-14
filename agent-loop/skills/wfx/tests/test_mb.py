import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kbfiles  # noqa: E402
from wfxlib import common, mb  # noqa: E402
from wfxlib.common import WfxError  # noqa: E402


class MbCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wfx-mb-"))
        self.root = self.tmp / "p"
        (self.root / "src").mkdir(parents=True)
        (self.root / "tests").mkdir()
        self.kb_dir = kbfiles.fill(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def edit(self, rel, fn):
        path = self.kb_dir / rel
        path.write_bytes(fn(path.read_bytes().decode("utf-8")).encode("utf-8"))

    def lint(self, **kwargs):
        return mb.lint_kb(mb.load_kb(self.root), **kwargs)

    def pack(self, slug="demo", **kwargs):
        return mb.build_pack(self.root, slug, **kwargs)


class LintTests(MbCase):
    def test_filled_kb_is_clean(self):
        errors, warnings = self.lint()
        self.assertEqual((errors, warnings), ([], []))

    def test_lint_findings(self):
        cases = {
            "duplicate id": ("glossary.md", lambda t: t.replace("id: glossary", "id: architecture"), "duplicate id", True),
            "bad kind": ("glossary.md", lambda t: t.replace("kind: topic", "kind: wiki"), "kind 'wiki'", True),
            "missing summary": ("glossary.md", lambda t: re.sub(r"summary: .*\n", "", t), "'summary' is missing", True),
            "secret": ("progress.md", lambda t: t + "\npassword: hunter2hunter2\n", "secret", True),
            "decision status": ("decisions/ADR-0001-csv-delimiter.md", lambda t: t.replace("status: accepted", "status: maybe"), "needs status", True),
            "duplicate fact": ("glossary.md", lambda t: t + "\n- [ARCH-1] duplicate\n", "fact id ARCH-1", True),
            "bad path": ("architecture.md", lambda t: t.replace("paths: [src/]", "paths: [../etc]"), "'..'", True),
            "bad date": ("progress.md", lambda t: re.sub(r"updated: .*", "updated: yesterday", t, count=1), "YYYY-MM-DD", True),
            "stale volatile": ("progress.md", lambda t: re.sub(r"updated: .*", "updated: 2020-01-01", t, count=1), "not updated for", False),
            "too long": ("conventions.md", lambda t: t + "\n".join("- line %d" % n for n in range(200)), "exceed the 150-line", False),
            "unknown supersedes": ("decisions/ADR-0001-csv-delimiter.md", lambda t: t.replace("status: accepted", "status: accepted\nsupersedes: adr-9999"), "unknown entry", False),
            "placeholder": ("glossary.md", lambda t: t + "\n- <FILL: later>\n", "placeholder", False),
            "missing section": ("decisions/ADR-0001-csv-delimiter.md", lambda t: t.replace("## Reopen Condition", "## Other"), "Reopen Condition", False),
            "status on non-decision": ("glossary.md", lambda t: t.replace("kind: topic", "kind: topic\nstatus: accepted"), "only applies to decisions", False),
        }
        for name, (rel, fn, needle, is_error) in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.kb_dir)
                kbfiles.fill(self.root)
                self.edit(rel, fn)
                errors, warnings = self.lint(check_index=False)
                found = errors if is_error else warnings
                self.assertTrue(any(needle in item for item in found), "%s not in %s" % (needle, found))

    def test_two_safety_entries_and_missing_front_matter(self):
        (self.kb_dir / "other-safety.md").write_text(
            "---\nid: other\ntitle: Other\nkind: safety\nsummary: x\nupdated: %s\n---\n# Other\n" % common.today(), encoding="utf-8")
        (self.kb_dir / "naked.md").write_text("# no front matter\n", encoding="utf-8")
        errors, _ = self.lint(check_index=False)
        self.assertTrue(any("more than one 'safety'" in item for item in errors))
        self.assertTrue(any("naked.md: missing front matter" in item for item in errors))

    def test_stale_index_is_reported_until_regenerated(self):
        self.edit("glossary.md", lambda t: t + "\n- [GLOS-2] Delimiter - the separator.\n")
        self.assertTrue(any("index.json is stale" in item for item in self.lint()[1]))
        mb.write_index(mb.load_kb(self.root), apply=True)
        self.assertEqual(self.lint()[1], [])

    def test_index_is_deterministic(self):
        first = (self.kb_dir / "index.json").read_bytes()
        result = mb.write_index(mb.load_kb(self.root), apply=True)
        self.assertEqual(result["changed"], [])
        self.assertEqual((self.kb_dir / "index.json").read_bytes(), first)
        index = json.loads(first)
        self.assertEqual(len(index["entries"]), 10)
        page = (self.kb_dir / "00-index.md").read_text(encoding="utf-8")
        for item in index["entries"]:
            self.assertIn("`%s`" % item["id"], page)
        dry = mb.write_index(mb.load_kb(self.root), apply=False)
        self.assertFalse(dry["applied"])

    def test_missing_folder_is_a_clear_error(self):
        with self.assertRaises(WfxError):
            mb.load_kb(self.root, "nope")


class InitTests(unittest.TestCase):
    def test_init_creates_unfilled_templates_once(self):
        tmp = Path(tempfile.mkdtemp(prefix="wfx-init-"))
        try:
            result = mb.init_kb(tmp, "memory-bank", "Demo")
            self.assertEqual(len(result["created"]), 9)
            self.assertEqual(mb.init_kb(tmp, "memory-bank", "Demo")["created"], [])
            kb = mb.load_kb(tmp)
            errors, warnings = mb.lint_kb(kb)
            self.assertEqual(errors, [])
            self.assertTrue(any("placeholder" in item for item in warnings))
            unfilled = sorted(entry.id for entry in kb.entries if entry.unfilled)
            self.assertNotIn("safety", unfilled)
            self.assertIn("architecture", unfilled)
            self.assertIn("Demo", (tmp / "memory-bank" / "architecture.md").read_text(encoding="utf-8"))
            packed = mb.build_pack(tmp, "demo")
            self.assertEqual([item["id"] for item in packed["pack"]["sources"]], ["safety"])
            self.assertTrue(any("no filled verification entry" in item for item in packed["pack"]["warnings"]))
            self.assertTrue(any("unfilled template" in item for item in packed["pack"]["warnings"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class PackTests(MbCase):
    def test_default_selection_and_roles_of_entries(self):
        pack = self.pack(query="zzz qqq")["pack"]
        reasons = {item["id"]: item["reason"] for item in pack["sources"]}
        self.assertEqual(reasons["safety"], "safety")
        self.assertEqual(reasons["verification"], "verification")
        self.assertEqual(reasons["architecture"], "core")
        self.assertEqual(reasons["progress"], "volatile")
        self.assertNotIn("glossary", reasons)
        self.assertNotIn("adr-0001", reasons)

    def test_topic_and_decision_selected_by_query_tags_and_paths(self):
        by_query = {item["id"] for item in self.pack("a", query="csv delimiter")["pack"]["sources"]}
        self.assertTrue({"glossary", "adr-0001"} <= by_query)
        by_tag = {item["id"] for item in self.pack("b", tags=["glossary"])["pack"]["sources"]}
        self.assertIn("glossary", by_tag)
        self.assertNotIn("adr-0001", by_tag)

    def test_lean_budget_and_non_accepted_decisions(self):
        lean = {item["id"] for item in self.pack("l", query="csv", lean=True)["pack"]["sources"]}
        self.assertEqual(lean, {"safety", "verification", "glossary", "adr-0001"})
        tight = self.pack("t", query="csv delimiter", budget=1000)["pack"]
        ids = {item["id"] for item in tight["sources"]}
        self.assertTrue({"safety", "verification"} <= ids)
        self.assertTrue(any(item["reason"] == "budget" for item in tight["omitted"]))
        self.edit("decisions/ADR-0001-csv-delimiter.md", lambda t: t.replace("status: accepted", "status: proposed"))
        proposed = self.pack("p", query="csv delimiter")["pack"]
        self.assertNotIn("adr-0001", {item["id"] for item in proposed["sources"]})
        self.assertIn({"id": "adr-0001", "reason": "proposed"}, [{"id": i["id"], "reason": i["reason"]} for i in proposed["omitted"]])
        forced = self.pack("f", include=["adr-0001"])["pack"]
        self.assertIn("adr-0001", {item["id"] for item in forced["sources"]})

    def test_fact_locators_point_at_the_fact_line_of_the_pack(self):
        result = self.pack(query="csv delimiter")
        text = (self.root / result["files"][0]).read_text(encoding="utf-8").split("\n")
        facts = result["pack"]["envelope"]["facts"]
        self.assertGreaterEqual(len(facts), 8)
        for fact in facts:
            line = int(re.match(r"line (\d+)", fact["locator"]).group(1))
            marker = "[%s]" % fact["id"][len("KB-"):]
            self.assertIn(marker, text[line - 1], fact)
            self.assertIn(fact["statement"], text[line - 1])
            self.assertEqual(fact["source_ref"], "KB-PACK")

    def test_envelope_fragments(self):
        envelope = self.pack()["pack"]["envelope"]
        self.assertEqual(envelope["constraints"], ["SAFE-1: Standard library only.", "SAFE-2: No production data in tests."])
        self.assertEqual(envelope["frozen_paths"], ["src/core.py", "vendor"])
        self.assertIn("Do not modify the frozen path src/core.py (Memory Bank safety entry)", envelope["exclusions"])
        first = envelope["verification"][0]
        self.assertEqual((first["id"], first["command"], first["match"]), ("VER-1", "python -m unittest discover -s tests", {"exit_code": 0}))
        artifact = envelope["artifacts"][0]
        self.assertEqual(artifact["id"], "KB-PACK")
        self.assertEqual(artifact["sha256"], common.sha256_file(self.root / artifact["path"]))

    def test_pack_is_create_only_and_frozen(self):
        first = self.pack()
        before = (self.root / first["files"][0]).read_bytes()
        self.edit("architecture.md", lambda t: t.replace("no third-party", "few third-party"))
        second = self.pack()
        self.assertEqual((first["revision"], second["revision"]), (1, 2))
        self.assertEqual((self.root / first["files"][0]).read_bytes(), before)
        self.assertNotEqual(first["pack"]["pack"]["sha256"], second["pack"]["pack"]["sha256"])

    def test_pack_refuses_a_kb_with_errors(self):
        self.edit("glossary.md", lambda t: t.replace("kind: topic", "kind: wiki"))
        with self.assertRaises(WfxError):
            self.pack()

    def test_extra_kb_is_namespaced(self):
        portfolio = self.tmp / "portfolio"
        (portfolio / "decisions").mkdir(parents=True)
        (portfolio / "decisions" / "ADR-0100-shared-contract.md").write_text("""---
id: adr-0100
title: Shared contract
kind: decision
summary: The orders and billing projects share a CSV contract.
tags: [csv, contract]
status: accepted
date: 2026-01-01
updated: 2026-01-01
---
# Decision Record: Shared contract

## Decision Point

Which contract?

## Options Evaluated

### Option A
- x

## Chosen: A

- [ADR100-1] Billing reads the exporter output unchanged.

## Reopen Condition

Billing changes.
""", encoding="utf-8")
        result = self.pack(query="csv contract", extra_specs=["portfolio=%s" % portfolio])
        pack = result["pack"]
        source = next(item for item in pack["sources"] if item["origin"] == "portfolio")
        self.assertEqual(source["id"], "portfolio.adr-0100")
        self.assertEqual(source["path"], "portfolio:decisions/ADR-0100-shared-contract.md")
        fact = next(item for item in pack["envelope"]["facts"] if "Billing" in item["statement"])
        self.assertEqual(fact["id"], "KB-portfolio-ADR100-1")
        self.assertEqual(pack["kb"]["extra"], [{"alias": "portfolio", "path": str(portfolio)}])
        self.assertEqual(mb.drift(self.root, "demo")["status"], "current")

    def test_drift_reports_changed_added_and_missing(self):
        self.pack(query="export")
        self.assertEqual(mb.drift(self.root, "demo")["status"], "current")
        self.assertEqual(mb.drift(self.root, "none-yet")["status"], "none")
        self.edit("architecture.md", lambda t: t + "\n- [ARCH-3] changed\n")
        drift = mb.drift(self.root, "demo")
        self.assertEqual((drift["status"], drift["changed"]), ("stale", ["architecture"]))
        (self.kb_dir / "progress.md").unlink()
        self.assertEqual(mb.drift(self.root, "demo")["missing"], ["progress"])
        self.edit("glossary.md", lambda t: t.replace("tags: [glossary, csv]", "tags: [glossary, csv, export]"))
        self.assertIn("glossary", mb.drift(self.root, "demo")["added"])


class ContextBlockTests(MbCase):
    def test_new_file_contains_constraints_frozen_paths_and_commands(self):
        result = mb.update_context(self.root, "memory-bank", None, apply=True)
        self.assertTrue(result["created"])
        text = (self.root / "project-context.md").read_text(encoding="utf-8")
        for needle in ("<!-- memory-bank:begin", "<!-- memory-bank:end -->", "[SAFE-1] Standard library only.", "`src/core.py`", "[VER-1]", "kb-pack.r<N>.md"):
            self.assertIn(needle, text)
        self.assertEqual(text.count("memory-bank:begin"), 1)

    def test_existing_file_keeps_user_text_and_newlines_and_is_idempotent(self):
        path = self.root / "project-context.md"
        path.write_bytes(b"# Mine\r\n\r\nKeep this sentence.\r\n")
        mb.update_context(self.root, "memory-bank", None, apply=True)
        data = path.read_bytes()
        self.assertIn(b"Keep this sentence.\r\n", data)
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        self.assertFalse(mb.update_context(self.root, "memory-bank", None, apply=True)["changed"])
        self.edit("safety.md", lambda t: t.replace("- [SAFE-2] No production data in tests.", "- [SAFE-2] No production data anywhere."))
        mb.update_context(self.root, "memory-bank", None, apply=True)
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count("memory-bank:begin"), 1)
        self.assertIn("anywhere", text)
        self.assertTrue(text.startswith("# Mine"))

    def test_dry_run_writes_nothing(self):
        result = mb.update_context(self.root, "memory-bank", None, apply=False)
        self.assertTrue(result["changed"] and not result["applied"])
        self.assertFalse((self.root / "project-context.md").exists())
        self.assertIn("+<!-- memory-bank:begin", result["diff"])

    def test_github_layout_context_is_found(self):
        (self.root / ".github").mkdir()
        (self.root / ".github" / "project-context.md").write_text("# Ctx\n", encoding="utf-8")
        self.assertEqual(mb.update_context(self.root, "memory-bank", None, apply=True)["file"], ".github/project-context.md")


class SelectionHelpers(unittest.TestCase):
    def test_keywords_and_verification_parser(self):
        self.assertEqual(mb.keywords("Add the CSV export, and the CSV tests"), ["csv", "export", "tests"])
        fact = mb.kbtext.Fact("VER-9", "Lint: `ruff check .` -> exit code 0", 1, "")
        self.assertEqual(mb.parse_verification(fact)["match"], {"exit_code": 0})
        self.assertIsNone(mb.parse_verification(mb.kbtext.Fact("VER-8", "no command here", 1, "")))
        free = mb.parse_verification(mb.kbtext.Fact("VER-7", "Smoke: `app --check` -> prints OK", 1, ""))
        self.assertNotIn("match", free)
        self.assertEqual(mb.parse_extra_specs(["a=/x", "/some/Path Name"]), [("a", "/x"), ("path-name", "/some/Path Name")])


if __name__ == "__main__":
    unittest.main()
