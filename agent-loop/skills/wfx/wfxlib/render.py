"""``wfx render-agents``: render the wfx agent files for the Copilot harness (the same idea as ``wf render-agents``).

agent-workflow's renderer only knows its own five agents for the ``copilot`` harness (an unknown agent is an error), so
the wfx agents are rendered here: tool names become the Copilot aliases, ``handoffs`` and ``argument-hint`` (not supported
there) are dropped, everything else is kept byte for byte.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from wfxlib.common import WfxError

TOOL_ALIASES = {
    "read_file": "read", "list_dir": "read", "file_search": "search", "grep_search": "search", "semantic_search": "search",
    "create_file": "edit", "apply_patch": "edit", "run_in_terminal": "execute", "get_errors": "read",
}
DROP_KEYS = ("handoffs", "argument-hint")
_KEY = re.compile(r"^([A-Za-z_][\w-]*):(.*)$")


def _split(text: str) -> Tuple[Optional[str], str]:
    norm = text.replace("\r\n", "\n")
    if not norm.startswith("---\n"):
        return None, norm
    end = norm.find("\n---", 3)
    while end != -1 and norm[end + 4:end + 5] not in ("", "\n"):
        end = norm.find("\n---", end + 1)
    if end == -1:
        return None, norm
    body = norm[end + 5:] if norm[end + 4:end + 5] == "\n" else ""
    return norm[4:end], body


def _blocks(front: str) -> List[Tuple[str, List[str]]]:
    blocks: List[Tuple[str, List[str]]] = []
    for line in front.split("\n"):
        match = _KEY.match(line)
        if match and not line.startswith((" ", "\t")):
            blocks.append((match.group(1), [line]))
        elif blocks:
            blocks[-1][1].append(line)
    return blocks


def render_copilot(text: str) -> str:
    front, body = _split(text)
    if front is None:
        raise WfxError("the agent file has no YAML front matter")
    out: List[str] = []
    for key, lines in _blocks(front):
        if key in DROP_KEYS:
            continue
        if key == "tools":
            tools: List[str] = []
            for line in lines[1:]:
                item = line.strip()
                if item.startswith("- "):
                    alias = TOOL_ALIASES.get(item[2:].strip(), item[2:].strip())
                    if alias not in tools:
                        tools.append(alias)
            out.append("tools:")
            out.extend("  - %s" % alias for alias in tools)
            continue
        out.extend(lines)
    return "---\n" + "\n".join(out).rstrip("\n") + "\n---\n" + body


WFX_AGENTS = ("memory-keeper.agent.md", "evaluator.agent.md", "optimizer.agent.md", "orchestrator.agent.md")


def render_directory(source: Path, out: Optional[Path], names: Tuple[str, ...] = WFX_AGENTS) -> Dict[str, str]:
    """Render the wfx agent files of ``source`` (written to ``out`` when given); returns ``{file name: status}``."""
    source = Path(source)
    files = [source / name for name in names if (source / name).is_file()]
    if not files:
        raise WfxError("%s holds none of the wfx agents (%s)" % (source, ", ".join(names)))
    if out is not None and Path(out).resolve() == source.resolve():
        raise WfxError("--out must differ from the source directory: the source files are never overwritten")
    results: Dict[str, str] = {}
    for path in files:
        original = path.read_bytes().decode("utf-8-sig")
        rendered = render_copilot(original)
        results[path.name] = "changed" if rendered != original.replace("\r\n", "\n") else "unchanged"
        if out is not None:
            target = Path(out) / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(rendered.encode("utf-8"))
    return results
