import argparse
import contextlib
import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kbfiles  # noqa: E402
import wf_fixture as fx  # noqa: E402
import wfx  # noqa: E402
from wfxlib import mb, mb_ops, orch, reflect, render  # noqa: E402
from wfxlib.common import WfxError  # noqa: E402

SUITE = Path(__file__).resolve().parents[3]
TEMPLATE = fx.template_root()
OUR_SKILLS = {"wfx", "memory-bank", "reflection-loop", "orchestrator"}
OUR_AGENTS = {"memory-keeper", "evaluator", "optimizer", "orchestrator"}
TEMPLATE_AGENTS = {"Promptizer", "Prompter", "Planner", "Executor", "MCP Agent"}
LOCAL_TOOLS = {"read_file", "list_dir", "file_search", "grep_search", "semantic_search", "apply_patch", "create_file", "run_in_terminal", "get_errors"}
TEXT_SUFFIXES = (".md", ".json")


def suite_files(*suffixes):
    """The Markdown/JSON files of the suite, without the recorded example project and bytecode."""
    return [p for p in sorted(SUITE.rglob("*")) if p.is_file() and p.suffix in (suffixes or TEXT_SUFFIXES) and "__pycache__" not in p.parts
            and p.relative_to(SUITE).parts[:2] != ("examples", "demo-project")]


def front(path):
    text = path.read_bytes().decode("utf-8-sig")
    block, _ = render._split(text)
    return None if block is None else {key: "\n".join(lines) for key, lines in render._blocks(block)}


def scalar(block):
    first = block.split("\n")[0].split(":", 1)[1].strip()
    if first in (">", ">-", "|", "|-"):
        return " ".join(line.strip() for line in block.split("\n")[1:])
    return first.strip("'\"")


class FrontMatterTests(unittest.TestCase):
    def test_agents(self):
        names = {}
        for path in sorted((SUITE / "agents").glob("*.agent.md")):
            meta = front(path)
            self.assertIsNotNone(meta, path.name)
            for key in ("description", "name", "user-invocable", "tools"):
                self.assertIn(key, meta, "%s lacks %s" % (path.name, key))
            name = scalar(meta["name"])
            self.assertNotIn(name, TEMPLATE_AGENTS, "name clash with an agent-workflow agent")
            names[name] = path
            tools = {line.strip()[2:] for line in meta["tools"].split("\n")[1:] if line.strip().startswith("- ")}
            self.assertTrue(tools <= LOCAL_TOOLS, "%s: unknown tools %s" % (path.name, tools - LOCAL_TOOLS))
            self.assertIn("read_file", tools)
        self.assertEqual(set(names), {"Memory Keeper", "Evaluator", "Optimizer", "Orchestrator"})
        known = set(names) | TEMPLATE_AGENTS
        for name, path in names.items():
            handoffs = front(path).get("handoffs", "")
            targets = re.findall(r"^\s+agent:\s*(.+?)\s*$", handoffs, re.M)
            self.assertTrue(targets, "%s declares no handoff" % path.name)
            for target in targets:
                self.assertIn(target, known, "%s hands off to unknown agent %s" % (path.name, target))

    def test_agent_bodies_have_the_sections_of_the_method(self):
        for path in sorted((SUITE / "agents").glob("*.agent.md")):
            text = path.read_text(encoding="utf-8")
            for heading in ("## Role", "## Orchestration Pattern", "## Responsibilities", "## Operating Rules", "## Output", "## Done When"):
                self.assertIn(heading, text, "%s lacks %s" % (path.name, heading))
            self.assertIn("Never run", text)

    def test_skills(self):
        folders = sorted(p for p in (SUITE / "skills").iterdir() if p.is_dir())
        self.assertEqual({p.name for p in folders}, {"wfx", "memory-bank", "reflection-loop", "orchestrator"})
        for folder in folders:
            meta = front(folder / "SKILL.md")
            self.assertIsNotNone(meta, folder.name)
            self.assertEqual(scalar(meta["name"]), folder.name)
            self.assertGreater(len(scalar(meta["description"])), 40)

    def test_instructions(self):
        files = sorted((SUITE / "instructions").glob("*.instructions.md"))
        self.assertEqual(len(files), 3)
        for path in files:
            meta = front(path)
            self.assertIn("description", meta)
            self.assertIn("applyTo", meta)


def setUpModule():
    if not (SUITE / "INTEGRATED_LOOP_EXAMPLE.md").is_file():
        raise unittest.SkipTest("these tests check the distributed package: run them from the agent-loop folder")


class ReferenceTests(unittest.TestCase):
    ROOTS = ("skills", "agents", "instructions")

    @staticmethod
    def belongs_to_agent_workflow(rel):
        parts = rel.split("/")
        if parts[0] == "skills" and len(parts) > 1:
            return parts[1] not in OUR_SKILLS
        if parts[0] == "agents" and len(parts) > 1:
            return parts[1].split(".")[0] not in OUR_AGENTS
        return parts[0] == "instructions" and len(parts) > 1 and not parts[1].startswith(("memory-bank", "reflection", "orchestration"))

    def resolve(self, token, source):
        rel = token.strip("`").rstrip(".,;:)")
        for base in (SUITE, TEMPLATE):
            if base is not None and (base / rel).exists():
                return True
        if TEMPLATE is None and self.belongs_to_agent_workflow(rel):
            return True  # a file of agent-workflow, and the template is not next to the suite
        if rel.startswith(("references/", "templates/", "contracts/")):
            for parent in source.parents:
                if (parent / rel).exists():
                    return True
        return False

    def test_every_mentioned_path_exists(self):
        pattern = re.compile(r"`((?:skills|agents|instructions)/[A-Za-z0-9_.\-/]+|(?:references|templates)/[A-Za-z0-9_.\-/]+)`")
        problems = []
        for path in suite_files(".md"):
            for token in pattern.findall(path.read_text(encoding="utf-8")):
                if "<" in token or "*" in token:
                    continue
                if token.endswith("/") and (SUITE / token).exists():
                    continue
                if not self.resolve(token, path):
                    problems.append("%s -> %s" % (path.relative_to(SUITE).as_posix(), token))
        self.assertEqual(problems, [])

    @staticmethod
    def anchors(path):
        found, in_fence = set(), False
        for line in path.read_text(encoding="utf-8").split("\n"):
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            match = None if in_fence else re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
            if match:
                found.add(re.sub(r"[^\w\- ]", "", match.group(1).lower()).replace(" ", "-"))
        return found

    def test_markdown_links_resolve(self):
        problems = []
        for path in suite_files(".md"):
            where = path.relative_to(SUITE).as_posix()
            for target in re.findall(r"\]\((?!https?:|mailto:)([^)\s]+)\)", path.read_text(encoding="utf-8")):
                name, _, fragment = target.partition("#")
                resolved = (path.parent / name).resolve() if name else path
                if name and SUITE not in resolved.parents and resolved != SUITE:
                    continue  # leaves the suite: the folder may live anywhere
                if not resolved.exists():
                    problems.append("%s -> %s" % (where, target))
                elif fragment and resolved.suffix == ".md" and fragment not in self.anchors(resolved):
                    problems.append("%s -> %s (no such heading)" % (where, target))
        self.assertEqual(problems, [])

    def test_tables_have_consistent_cells(self):
        problems = []
        cell = re.compile(r"(?<!\\)\|")
        for path in suite_files(".md"):
            header = None
            in_fence = False
            for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
                if line.strip().startswith("```"):
                    in_fence = not in_fence
                if in_fence or not line.startswith("|"):
                    header = None
                    continue
                count = len(cell.split(line.rstrip())) - 2
                if header is None:
                    header = count
                elif count != header:
                    problems.append("%s:%d has %d cells, the table has %d" % (path.relative_to(SUITE).as_posix(), number, count, header))
        self.assertEqual(problems, [])


class CliMentionTests(unittest.TestCase):
    @staticmethod
    def command_table():
        parser, _ = wfx.build_parser()
        table = {}

        def options(sub):
            return {opt for action in sub._actions for opt in action.option_strings}

        top = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        for name, sub in top.choices.items():
            inner = next((a for a in sub._actions if isinstance(a, argparse._SubParsersAction)), None)
            if inner is None:
                table[(name, None)] = options(sub)
            else:
                for child, child_parser in inner.choices.items():
                    table[(name, child)] = options(child_parser)
        return table

    @staticmethod
    def candidates(text):
        in_fence, buffer = False, ""
        for line in text.split("\n"):
            if line.strip().startswith("```"):
                in_fence, buffer = not in_fence, ""
                continue
            if in_fence:
                piece = line.rstrip()
                if piece.endswith("\\"):
                    buffer += piece[:-1] + " "
                    continue
                yield (buffer + piece).strip().lstrip("$ ").strip()
                buffer = ""
            else:
                for match in re.finditer(r"`([^`]+)`", line):
                    yield match.group(1)

    def test_every_wfx_command_and_flag_in_the_docs_exists(self):
        table = self.command_table()
        groups = {group for group, _ in table}
        problems = []
        command = re.compile(r"(?:python (?:\.github/)?skills/wfx/wfx\.py|wfx)\s+([a-z][a-z-]*)(?:\s+([a-z][a-z-]*))?")
        for path in suite_files(".md"):
            where = path.relative_to(SUITE).as_posix()
            for code in self.candidates(path.read_text(encoding="utf-8")):
                found = command.match(code)
                if not found:
                    continue
                group, sub = found.group(1), found.group(2)
                if (group, sub) in table:
                    key = (group, sub)
                elif (group, None) in table:
                    key = (group, None)
                elif group in groups and sub is None:
                    continue
                else:
                    problems.append("%s: unknown command %r" % (where, code[:80]))
                    continue
                single = re.split(r"\s&&\s|\s;\s|\s#\s|\s\|\s|\\\|", code)[0]
                known = table[key] | {"-h", "--help"}
                for flag in re.findall(r"(?<![\w-])(--[a-z][a-z0-9-]*)", single):
                    if flag not in known:
                        problems.append("%s: `%s` has no option %s" % (where, " ".join(k for k in key if k), flag))
        self.assertEqual(problems, [])

    def test_every_command_is_documented_in_the_wfx_skill(self):
        text = (SUITE / "skills/wfx/SKILL.md").read_text(encoding="utf-8")
        for group, sub in self.command_table():
            needle = "wfx %s %s" % (group, sub) if sub else "wfx %s" % group
            self.assertIn(needle, text, needle)


class PackageTests(unittest.TestCase):
    def test_version_is_consistent(self):
        from wfxlib import __version__
        self.assertEqual((SUITE / "VERSION").read_text().strip(), __version__)
        self.assertIn("## [%s]" % __version__, (SUITE / "CHANGELOG.md").read_text(encoding="utf-8"))

    def test_every_contract_is_documented(self):
        text = (SUITE / "skills/wfx/SKILL.md").read_text(encoding="utf-8")
        for schema in sorted((SUITE / "skills/wfx/contracts").glob("*.schema.json")):
            kind = schema.name[: -len(".schema.json")]
            self.assertIn("`%s`" % kind, text, kind)

    def test_templates_are_usable(self):
        schema = json.loads((SUITE / "skills/wfx/contracts/review.schema.json").read_text(encoding="utf-8"))
        review = json.loads((SUITE / "skills/reflection-loop/templates/review.template.json").read_text(encoding="utf-8"))
        self.assertTrue(set(schema["required"]) <= set(review), set(schema["required"]) - set(review))
        self.assertTrue(set(review) <= set(schema["properties"]))
        errors, _ = reflect.validate_review(SUITE, review)
        self.assertTrue(errors, "a review that still has placeholders must not validate")
        tmp = Path(tempfile.mkdtemp(prefix="wfx-pkg-"))
        try:
            request = json.loads((SUITE / "skills/orchestrator/templates/request.template.json").read_text(encoding="utf-8"))
            self.assertIn("<FILL", json.dumps(request))
            filled = copy.deepcopy(request)
            filled["objective"] = "Add a CSV export function to src/exporter.py with a unit test"
            filled["scope"] = {"allowed_paths": ["src", "tests"], "exclusions": ["No change to src/core.py"], "constraints": ["Standard library only"]}
            filled["acceptance_hints"][0]["condition"] = "to_csv joins the values with commas"
            filled["acceptance_hints"][0]["verification"].update(instruction=fx.PY_CHECK_1, expected_result="exit code 0")
            filled["non_goals"] = ["No new dependency"]
            filled["assumptions"] = ["The exporter lives in src/"]
            self.assertNotIn("<FILL", json.dumps(filled))
            root = tmp / "p"
            (root / "WORKFLOW_HANDOFFS" / "demo").mkdir(parents=True)
            (root / "src").mkdir()
            orch.open_loop(root, "demo", "Add a CSV export")
            _, _, packet = orch.build_request(root, "demo", optimized=filled, author="test")
            self.assertTrue(packet["quality"]["passed"], packet["quality"])

            ops = json.loads((SUITE / "skills/memory-bank/templates/proposal-ops.example.json").read_text(encoding="utf-8"))["ops"]
            kbfiles.fill(tmp)
            self.assertEqual(mb_ops.plan_ops(mb.load_kb(tmp), ops).errors, [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_agents_render_for_the_copilot_harness(self):
        out = Path(tempfile.mkdtemp(prefix="wfx-render-"))
        try:
            results = render.render_directory(SUITE / "agents", out)
            self.assertEqual(sorted(results), sorted(render.WFX_AGENTS))
            self.assertTrue(all(state == "changed" for state in results.values()))
            for path in out.glob("*.agent.md"):
                text = path.read_text(encoding="utf-8")
                block, body = render._split(text)
                self.assertNotIn("handoffs:", block)
                self.assertNotIn("argument-hint:", block)
                self.assertIn("  - read", block)
                self.assertNotIn("read_file", block)
                self.assertEqual(body, render._split((SUITE / "agents" / path.name).read_text(encoding="utf-8"))[1])
            with self.assertRaises(WfxError):
                render.render_directory(SUITE / "agents", SUITE / "agents")
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_render_is_idempotent_and_keeps_unknown_keys(self):
        text = "---\ndescription: >-\n  hi\nname: X\nargument-hint: >-\n  drop\ntools:\n  - read_file\n  - list_dir\n  - run_in_terminal\nmodel: gpt\nhandoffs:\n  - label: a\n    agent: B\n---\nbody\n"
        once = render.render_copilot(text)
        self.assertEqual(once, "---\ndescription: >-\n  hi\nname: X\ntools:\n  - read\n  - execute\nmodel: gpt\n---\nbody\n")
        self.assertEqual(render.render_copilot(once), once)

    @unittest.skipUnless(fx.WF is not None, "agent-workflow template not found")
    def test_agent_workflow_reads_our_agent_files(self):
        project = fx.Project()
        try:
            for path in (SUITE / "agents").glob("*.agent.md"):
                project.write("agents/" + path.name, path.read_bytes().decode("utf-8"))
            done = project.wf("render-agents", "--harness", "local", "--source", str(project.root / "agents"))
            for name in ("Memory Keeper", "Evaluator", "Optimizer", "Orchestrator"):
                self.assertIn("(%s): unchanged" % name, done.stdout)
        finally:
            project.cleanup()

    @unittest.skipUnless(TEMPLATE is not None and TEMPLATE.is_dir(), "agent-workflow template not found")
    def test_names_do_not_clash_with_agent_workflow(self):
        for folder, pattern in (("agents", "*.agent.md"), ("instructions", "*.instructions.md")):
            ours = {p.name for p in (SUITE / folder).glob(pattern)}
            self.assertTrue(ours, folder)
            self.assertEqual(ours & {p.name for p in (TEMPLATE / folder).glob(pattern)}, set(), folder)
        ours = {p.name for p in (SUITE / "skills").iterdir() if p.is_dir()}
        self.assertEqual(ours & {p.name for p in (TEMPLATE / "skills").iterdir() if p.is_dir()}, set())


@unittest.skipUnless(fx.WF is not None and fx.HAVE_SCHEMA, "agent-workflow template or jsonschema not available")
class ExampleTests(unittest.TestCase):
    """examples/demo-project is a real run of the loop: the real wf and wfx must still accept every file of it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="wfx-example-"))
        cls.root = cls.tmp / "demo project"
        shutil.copytree(SUITE / "examples" / "demo-project", cls.root)
        cls.env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def wf(self, *args):
        return subprocess.run([sys.executable, "-B", str(fx.WF), *args], cwd=str(self.root), env=self.env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def wfx(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = wfx.main(list(args) + ["--root", str(self.root)])
        return code, out.getvalue()

    def test_every_agent_workflow_envelope_validates_with_the_real_wf(self):
        files = sorted((self.root / "WORKFLOW_HANDOFFS" / "demo").glob("*.json"))
        self.assertGreaterEqual(len(files), 11)
        for path in files:
            flags = ["--require-approved-plan"] if path.name.endswith(".approved.json") else []
            done = self.wf("validate", path.relative_to(self.root).as_posix(), "--check-files", *flags)
            self.assertEqual(done.returncode, 0, "%s\n%s%s" % (path.name, done.stdout, done.stderr))

    def test_every_sidecar_validates_with_wfx(self):
        task = self.root / "WORKFLOW_HANDOFFS" / "demo"
        files = [path for sub in ("context", "orchestration", "reflection") for path in sorted((task / sub).rglob("*.json"))]
        files.append(self.root / "memory-bank" / "index.json")
        self.assertGreaterEqual(len(files), 18)
        code, out = self.wfx("validate", *[path.relative_to(self.root).as_posix() for path in files])
        self.assertEqual(code, 0, out)
        self.assertNotIn("INVALID", out)

    def test_the_loop_is_closed_the_gate_accepts_and_the_memory_bank_lints(self):
        _, out = self.wfx("orch", "status", "demo", "--json")
        state = json.loads(out)
        self.assertEqual((state["phase"], state["stage"], state["iteration"]), ("closed", "accepted", 2))
        code, out = self.wfx("reflect", "gate", "demo")
        self.assertEqual(code, 0, out)
        code, out = self.wfx("mb", "lint")
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
