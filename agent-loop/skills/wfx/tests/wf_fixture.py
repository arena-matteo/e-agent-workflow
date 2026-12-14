"""Test support: build real agent-workflow 2.x task folders by driving its own command line.

The template is only *read* (it is located next to this suite, or through ``WF_PY``) and every child process runs
with ``PYTHONDONTWRITEBYTECODE`` so that the template tree is never modified. All work happens in a scratch project
below the system temp directory.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SUITE_ROOT = Path(__file__).resolve().parents[3]
WFX_DIR = Path(__file__).resolve().parents[1]
if str(WFX_DIR) not in sys.path:
    sys.path.insert(0, str(WFX_DIR))


def find_wf() -> Optional[Path]:
    configured = os.environ.get("WF_PY")
    if configured and Path(configured).is_file():
        return Path(configured).resolve()
    installed = SUITE_ROOT / "skills" / "agent-workflow" / "wf.py"  # the suite installed next to agent-workflow
    if installed.is_file():
        return installed.resolve()
    for candidate in sorted(SUITE_ROOT.parent.glob("agent-workflow2*/skills/agent-workflow/wf.py")):
        return candidate.resolve()
    return None


WF = find_wf()


def template_root() -> Optional[Path]:
    """The agent-workflow template folder, when ``wf.py`` belongs to one (not to a project it was installed into)."""
    if WF is None:
        return None
    root = WF.parents[2]
    return root if (root / "MANIFEST.json").is_file() else None
HAVE_SCHEMA = importlib.util.find_spec("jsonschema") is not None
requires_wf = unittest.skipUnless(WF is not None and HAVE_SCHEMA, "agent-workflow 2.x template or jsonschema not available")

PY_CHECK_1 = (
    "python -c \"import sys; sys.path.insert(0, 'src'); import exporter; "
    "sys.exit(0 if exporter.to_csv([1, 2, 3]) == '1,2,3' else 1)\""
)
PY_CHECK_2 = "python -m unittest discover -s tests"
PY_CHECK_3 = (
    "python -c \"import sys; sys.path.insert(0, 'src'); import exporter; "
    "sys.exit(0 if exporter.to_csv(['a,b', 'c']) == '\\\"a,b\\\",c' else 1)\""
)

EXPORTER_SRC = "def to_csv(values):\n    return ','.join(str(item) for item in values)\n"
EXPORTER_SRC_FIXED = (
    "def _cell(value):\n    text = str(value)\n    return '\"%s\"' % text if ',' in text else text\n\n\n"
    "def to_csv(values):\n    return ','.join(_cell(item) for item in values)\n"
)
EXPORTER_TEST = (
    "import sys\nimport unittest\n\nsys.path.insert(0, 'src')\nimport exporter\n\n\n"
    "class ExportTest(unittest.TestCase):\n    def test_csv(self):\n"
    "        self.assertEqual(exporter.to_csv([1, 2, 3]), '1,2,3')\n\n\nif __name__ == '__main__':\n    unittest.main()\n"
)


def check(instruction: str) -> Dict[str, Any]:
    return {"kind": "command", "instruction": instruction, "expected_result": "exit code 0", "match": {"exit_code": 0}}


CRITERIA = {
    "AC1": {"id": "AC1", "condition": "to_csv joins the values with commas", "verification": check(PY_CHECK_1)},
    "AC2": {"id": "AC2", "condition": "the unit tests of the exporter pass", "verification": check(PY_CHECK_2)},
    "AC3": {"id": "AC3", "condition": "values that contain commas are quoted", "verification": check(PY_CHECK_3)},
}


def canonical_digest(document: Dict[str, Any]) -> str:
    content = {key: value for key, value in document.items() if key not in ("handoff_id", "created_at", "approval")}
    raw = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class Project:
    """A scratch project plus a driver for the real ``wf`` command line."""

    def __init__(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="wfx-test-"))
        self.root = self.tmp / "proj with space"
        self.root.mkdir()
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        self.env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + self.env.get("PATH", "")

    # ---- files
    def cleanup(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8")

    def load(self, rel: str) -> Any:
        return json.loads(self.read(rel))

    def dump(self, rel: str, document: Any) -> Path:
        return self.write(rel, json.dumps(document, indent=2, ensure_ascii=False) + "\n")

    # ---- the real wf
    def wf(self, *args: str, expect: Optional[int] = 0) -> "subprocess.CompletedProcess[str]":
        assert WF is not None
        done = subprocess.run(
            [sys.executable, "-B", str(WF), *args], cwd=str(self.root), env=self.env,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if expect is not None and done.returncode != expect:
            raise AssertionError("wf %s -> %d (expected %d)\nSTDOUT:\n%s\nSTDERR:\n%s" % (
                " ".join(args), done.returncode, expect, done.stdout, done.stderr))
        return done

    def validate(self, rel: str, *flags: str) -> "subprocess.CompletedProcess[str]":
        return self.wf("validate", rel, "--check-files", *flags, expect=0)

    # ---- authoring the way the roles do
    def seed_project(self) -> None:
        self.write("README.md", "# Demo project\n\nSmall exporter used by the tests.\n")
        self.write("src/core.py", "def values():\n    return [1, 2, 3]\n")

    def new(self, stage: str, slug: str, *extra: str) -> str:
        done = self.wf("new", stage, slug, *extra)
        match = re.search(r"Created (\S+)", done.stdout)
        assert match, done.stdout
        return match.group(1)

    def author_brief(
        self, slug: str = "demo", criteria: Sequence[str] = ("AC1", "AC2"), extra_artifacts: Sequence[Dict[str, Any]] = (),
        extra_facts: Sequence[Dict[str, Any]] = (), change: Optional[Dict[str, Any]] = None, objective: Optional[str] = None,
        constraints: Sequence[str] = ("Standard library only",),
    ) -> str:
        objective = objective or "Add a CSV export function to src/exporter.py with a unit test"
        rel = self.new("brief", slug, "--objective", objective, "--allow", "src")
        document = self.load(rel)
        document["intent"]["objective"] = objective
        document["scope"] = {
            "allowed_paths": ["src", "tests", "WORKFLOW_HANDOFFS/%s" % slug],
            "exclusions": ["No change to src/core.py"], "constraints": list(constraints),
        }
        document["context"]["facts"] = [
            {"id": "F1", "statement": "The project is a small Python package under src/", "source_ref": "A1", "locator": "line 3"}
        ] + list(extra_facts)
        document["artifacts"] = [{"id": "A1", "path": "README.md", "purpose": "Project overview"}] + list(extra_artifacts)
        document["acceptance_criteria"] = [copy.deepcopy(CRITERIA[name]) for name in criteria]
        document["payload"] = {"summary": "Add to_csv to a new module and test it; keep core untouched."}
        if change is not None:
            document["payload"] = {
                "summary": "CHANGE kind=%s task=%s baseline_plan=%s rev=%d\n%s" % (
                    change["kind"], slug, change["baseline_plan"]["path"], change["baseline_plan"]["revision"], change["trigger"]),
                "change": change,
            }
        self.dump(rel, document)
        self.validate(rel)
        return rel

    def author_prompt(self, slug: str, brief_rel: str) -> str:
        brief = self.load(brief_rel)
        rel = self.new("prompt", slug)
        document = self.load(rel)
        for key in ("intent", "scope", "context", "artifacts", "acceptance_criteria"):
            document[key] = copy.deepcopy(brief[key])
        document["payload"] = {
            "implementation_prompt": "## Objective\n%s\n## DONE WHEN\nevery criterion passes" % brief["intent"]["objective"],
            "done_when": "every criterion PASS",
        }
        if "change" in brief["payload"]:
            document["payload"]["change"] = copy.deepcopy(brief["payload"]["change"])
        self.dump(rel, document)
        self.validate(rel)
        return rel

    def author_plan(self, slug: str, prompt_rel: str, steps: Sequence[Dict[str, Any]]) -> str:
        prompt = self.load(prompt_rel)
        rel = self.new("plan", slug)
        document = self.load(rel)
        for key in ("intent", "scope", "context", "artifacts", "acceptance_criteria"):
            document[key] = copy.deepcopy(prompt[key])
        document["payload"] = {
            "summary": "Steps authored by the test", "decision_record": None,
            "risk": {"level": "LOW", "triggers": ["Small test change, no higher trigger applies"]}, "steps": list(steps),
        }
        self.dump(rel, document)
        self.validate(rel)
        return rel

    def approve(self, plan_rel: str) -> str:
        document = self.load(plan_rel)
        self.wf("approve", plan_rel, "--approver", "tester", "--statement", "Approved %s for the tests" % plan_rel,
                "--source-ref", "test-suite", "--confirm", canonical_digest(document)[:8])
        approved = plan_rel.replace(".json", ".approved.json")
        self.validate(approved, "--require-approved-plan")
        return approved

    @staticmethod
    def step(step_id: str, action: str, paths: Sequence[str], criterion: str, depends_on: Sequence[str] = ()) -> Dict[str, Any]:
        return {"id": step_id, "action": action, "paths": list(paths), "depends_on": list(depends_on), "acceptance_refs": [criterion],
                "verification": copy.deepcopy(CRITERIA[criterion]["verification"])}

    def run_step(self, slug: str, plan_rel: str, step_id: str, files: Dict[str, str], criteria: Sequence[str], cycles: int = 0) -> None:
        """One Executor invocation: preflight, change, check, report, finish."""
        self.wf("step", "start", plan_rel, step_id)
        for rel, text in files.items():
            self.write(rel, text)
        self.wf("check", plan_rel, step_id)
        args = ["report", slug, "--plan", plan_rel, "--step", step_id, "--cycles", str(cycles), "--status", "PASS"]
        for criterion in criteria:
            args += ["--result", "%s=PASS:WORKFLOW_HANDOFFS/%s/evidence/%s.%s.r1.json" % (criterion, slug, step_id, criterion)]
        self.wf(*args)
        self.wf("step", "finish", slug)

    def author_chain(self, slug: str = "demo", **kwargs: Any) -> str:
        """Brief, prompt and plan r1 plus ``wf approve``; returns the approved plan path (relative)."""
        brief = self.author_brief(slug, **kwargs)
        prompt = self.author_prompt(slug, brief)
        plan = self.author_plan(slug, prompt, [
            self.step("step-1", "Create src/exporter.py with to_csv", ["src/exporter.py"], "AC1"),
            self.step("step-2", "Create tests/test_exporter.py", ["tests/test_exporter.py"], "AC2", ["step-1"]),
        ])
        return self.approve(plan)

    def deliver(self, slug: str = "demo", **kwargs: Any) -> str:
        """A complete delivered task (both steps PASS). Returns the approved plan path, relative to the project."""
        self.seed_project()
        plan_rel = self.author_chain(slug, **kwargs)
        self.run_step(slug, plan_rel, "step-1", {"src/exporter.py": EXPORTER_SRC}, ["AC1"])
        self.run_step(slug, plan_rel, "step-2", {"tests/test_exporter.py": EXPORTER_TEST}, ["AC2"])
        return plan_rel
