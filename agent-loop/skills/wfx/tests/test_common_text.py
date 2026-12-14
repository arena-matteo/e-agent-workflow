import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wfxlib import common, kbtext  # noqa: E402
from wfxlib.common import ExistsError, WfxError  # noqa: E402

SAMPLE = """---
id: architecture
title: Architecture
kind: core
summary: How it fits together
tags: [structure, modules]
paths: [src/, tests/]
updated: 2026-12-11
---
# Architecture

## Overview

Text here.

- [ARCH-1] The exporter never imports the UI layer.
- [ARCH-2] Data flows one way.

```md
- [ARCH-9] inside a fence is ignored
## Not a heading
```

## Modules

### Exporter

- item a

### Core

- item b

## Notes

last
"""


class CommonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wfx-unit-"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_slug_rules_match_wf(self):
        for good in ("demo", "a.b-c_1", "x" * 64, "report-export"):
            self.assertTrue(common.valid_slug(good), good)
        for bad in ("", "../x", "con", "nul.txt", "a/b", "x" * 65, "-a", "a.", "a..b", "COM1", None, 5):
            self.assertFalse(common.valid_slug(bad), bad)
        with self.assertRaises(WfxError):
            common.require_slug("../x")

    def test_clean_rel(self):
        self.assertEqual(common.clean_rel("a\\b/./c"), "a/b/c")
        for bad in ("/abs", "C:\\x", "../x", "a/../b", "a<b", "", "  ", "a|b"):
            with self.assertRaises(WfxError, msg=bad):
                common.clean_rel(bad)

    def test_scope_helpers(self):
        self.assertTrue(common.in_scope("src/a.py", ["src"]))
        self.assertFalse(common.in_scope("srcx/a.py", ["src"]))
        self.assertTrue(common.is_within("src/core.py", "src/core.py"))
        self.assertTrue(common.is_within("vendor/x/y", "vendor/"))
        self.assertFalse(common.is_within("src", "src/core.py"))
        self.assertTrue(common.paths_overlap("src", "src/core.py"))
        self.assertFalse(common.paths_overlap("src", "tests"))

    def test_secret_scan(self):
        self.assertIn("AWS access key id", common.scan_secrets("key AKIAABCDEFGHIJKLMNOP here"))
        self.assertIn("private key block", common.scan_secrets("-----BEGIN RSA PRIVATE KEY-----"))
        self.assertIn("secret assignment", common.scan_secrets("password: hunter2hunter2"))
        self.assertEqual(common.scan_secrets("password: ********"), [])
        self.assertEqual(common.scan_secrets("the password policy is documented"), [])
        self.assertEqual(common.scan_secrets("token: <redacted>"), [])

    def test_write_new_is_create_only_and_lf(self):
        path = common.write_new(self.tmp / "a" / "x.txt", "one\r\ntwo\r\n")
        self.assertEqual(path.read_bytes(), b"one\ntwo\n")
        with self.assertRaises(ExistsError):
            common.write_new(path, "again")
        self.assertEqual(path.read_bytes(), b"one\ntwo\n")

    def test_write_atomic_keeps_requested_newline(self):
        target = self.tmp / "f.md"
        common.write_atomic(target, "a\nb\n", "\r\n")
        self.assertEqual(target.read_bytes(), b"a\r\nb\r\n")
        common.write_atomic(target, "c\r\nd\r\n")
        self.assertEqual(target.read_bytes(), b"c\nd\n")

    def test_create_set_rolls_back_and_takes_the_next_revision(self):
        directory = self.tmp / "d"

        def builder(number):
            if number == 1:  # somebody else takes r1.json between our two writes
                directory.mkdir(parents=True, exist_ok=True)
                (directory / "x.r1.json").write_text("taken")
            return {".md": "md %d" % number, ".json": "json %d" % number}

        number, created = common.create_set(directory, "x", builder)
        self.assertEqual(number, 2)
        self.assertEqual(sorted(path.name for path in created), ["x.r2.json", "x.r2.md"])
        self.assertFalse((directory / "x.r1.md").exists())
        self.assertEqual((directory / "x.r1.json").read_text(), "taken")

    def test_revision_helpers(self):
        directory = self.tmp / "r"
        directory.mkdir()
        self.assertEqual(common.next_revision(directory, "review"), 1)
        for name in ("review.r1.json", "review.r3.json", "review.security.r9.json", "other.r7.json"):
            (directory / name).write_text("{}")
        self.assertEqual(common.next_revision(directory, "review"), 4)
        self.assertEqual(common.latest_file(directory, "review")[0], 3)
        self.assertEqual([n for n, _ in common.all_files(directory, "review")], [1, 3])
        self.assertEqual(common.next_revision(directory, "kb-proposal", tag="p"), 1)

    def test_first_sentence_and_digests(self):
        self.assertEqual(common.first_sentence("Add it. Then more."), "Add it.")
        self.assertTrue(common.first_sentence("x" * 500, 50).endswith("…"))
        self.assertEqual(common.normalized_sha256_bytes(b"a\r\nb"), common.normalized_sha256_bytes(b"a\nb"))
        self.assertNotEqual(common.sha256_bytes(b"a\r\nb"), common.sha256_bytes(b"a\nb"))
        self.assertEqual(common.canonical_digest({"b": 1, "a": 2}), common.canonical_digest({"a": 2, "b": 1}))

    def test_find_project_root_follows_wf_rule(self):
        (self.tmp / "p" / "WORKFLOW_HANDOFFS").mkdir(parents=True)
        (self.tmp / "p" / "src" / "deep").mkdir(parents=True)
        self.assertEqual(common.find_project_root(self.tmp / "p" / "src" / "deep"), (self.tmp / "p").resolve())


class KbTextTests(unittest.TestCase):
    def test_front_matter(self):
        meta, body, offset = kbtext.split_front_matter(SAMPLE)
        self.assertEqual(meta["id"], "architecture")
        self.assertEqual(meta["tags"], ["structure", "modules"])
        self.assertEqual(meta["paths"], ["src/", "tests/"])
        self.assertEqual(offset, 9)
        self.assertTrue(body.startswith("# Architecture"))
        self.assertEqual(kbtext.split_front_matter("no front matter")[0], None)
        crlf = SAMPLE.replace("\n", "\r\n")
        self.assertEqual(kbtext.split_front_matter(crlf)[0]["title"], "Architecture")
        self.assertEqual(kbtext.parse_meta("a: [x, y]\nb:\n- one\n- two\nc: null\nd: \"q: r\"")["b"], ["one", "two"])

    def test_facts_ignore_fences_and_carry_lines_and_sections(self):
        meta, body, offset = kbtext.split_front_matter(SAMPLE)
        facts = kbtext.extract_facts(body, offset)
        self.assertEqual([(f.id, f.section) for f in facts], [("ARCH-1", "Overview"), ("ARCH-2", "Overview")])
        lines = SAMPLE.split("\n")
        for fact in facts:
            self.assertIn("[%s]" % fact.id, lines[fact.line - 1])

    def test_sections_and_headings_in_fences(self):
        _, body, _ = kbtext.split_front_matter(SAMPLE)
        titles = [s.title for s in kbtext.parse_sections(body.split("\n"))]
        self.assertEqual(titles, ["Architecture", "Overview", "Modules", "Exporter", "Core", "Notes"])
        self.assertTrue(kbtext.has_section(SAMPLE, "Modules > Core"))
        self.assertFalse(kbtext.has_section(SAMPLE, "Not a heading"))
        with self.assertRaises(WfxError):
            kbtext.find_section(["# A", "## X", "## X"], "X")

    def test_append_to_section(self):
        out = kbtext.append_to_section(SAMPLE, "Overview", "- [ARCH-3] New.")
        self.assertIn("```\n\n- [ARCH-3] New.\n\n## Modules", out)
        out = kbtext.append_to_section("# T\n\n## A\n\n- one\n\n## B\n", "A", "- two")
        self.assertIn("- one\n- two\n\n## B", out)
        out = kbtext.append_to_section("# T\n\n## A\n## B\n", "A", "- first")
        self.assertIn("## A\n\n- first\n\n## B", out)
        crlf = kbtext.append_to_section("# T\r\n\r\n## A\r\n\r\n- one\r\n", "A", "- two")
        self.assertNotIn("\n-", crlf.replace("\r\n", ""))
        self.assertTrue(crlf.endswith("\r\n"))

    def test_replace_section_body_keeps_subsections(self):
        out = kbtext.replace_section_body(SAMPLE, "Modules", "- brand new")
        self.assertIn("## Modules\n\n- brand new\n\n### Exporter", out)
        self.assertIn("- item a", out)

    def test_set_front_matter_field(self):
        self.assertIn("updated: 2027-01-01\n", kbtext.set_front_matter_field(SAMPLE, "updated", "2027-01-01"))
        self.assertIn("tags: [a, b]\n", kbtext.set_front_matter_field(SAMPLE, "tags", ["a", "b"]))
        added = kbtext.set_front_matter_field(SAMPLE, "status", "accepted")
        self.assertIn("status: accepted\n---", added)
        self.assertEqual(kbtext.split_front_matter(added)[0]["status"], "accepted")
        with self.assertRaises(WfxError):
            kbtext.set_front_matter_field("no front matter", "a", "b")
        self.assertEqual(kbtext.render_value("a: b"), '"a: b"')

    def test_demote_and_drop_title(self):
        lines = ["# Architecture", "", "## Overview", "```", "# keep", "```", "text"]
        self.assertEqual(kbtext.drop_leading_title(lines, "Architecture"), 2)
        self.assertEqual(kbtext.demote_headings(lines[2:], 1), ["### Overview", "```", "# keep", "```", "text"])

    def test_unfilled_detection(self):
        unfilled = "# T\n\n<!-- note\nmore -->\n\n## A\n\n- [X-1] <FILL: one>\n- <FILL: two>\n"
        self.assertTrue(kbtext.is_unfilled(unfilled))
        self.assertFalse(kbtext.is_unfilled(unfilled + "- real content\n"))
        self.assertFalse(kbtext.is_unfilled("# T\n\n## A\n"))
        self.assertEqual(kbtext.count_placeholders(unfilled), 2)


if __name__ == "__main__":
    unittest.main()
