"""Markdown helpers for Memory Bank entries: front matter, sections, fact lines (standard library only).

An entry is a Markdown file that starts with a small front-matter block (``key: value`` lines, inline ``[a, b]`` lists or
``- item`` blocks). A *fact line* is a list item that starts with a stable id: ``- [ARCH-3] The export module never
imports the UI layer.`` Facts are the unit that travels into an agent-workflow envelope (``context.facts``).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Tuple

from wfxlib.common import WfxError

FACT_ID = r"[A-Z][A-Z0-9]{1,9}-\d{1,4}"
FACT_RE = re.compile(r"^\s*[-*]\s+\[(?P<id>%s)\]\s+(?P<text>\S.*?)\s*$" % FACT_ID)
FACT_ID_RE = re.compile(r"^%s$" % FACT_ID)
HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})[ \t]+(?P<title>.+?)[ \t]*#*[ \t]*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
KEY_RE = re.compile(r"^([A-Za-z_][\w-]*):(?:[ \t]+(.*))?$")
ANCHOR_RE = re.compile(r"\s*\{#[^}]*\}\s*$")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
PLACEHOLDER = "<FILL"


# --------------------------------------------------------------------------- front matter

def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _parse_value(value: str) -> Any:
    text = value.strip()
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        return [_unquote(item) for item in inner.split(",") if item.strip()] if inner else []
    if text in ("null", "~"):
        return None
    return _unquote(text)


def parse_meta(front: str) -> Dict[str, Any]:
    meta: Dict[str, Any] = {}
    key: Optional[str] = None
    for raw in front.split("\n"):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        match = KEY_RE.match(raw)
        if match and not raw.startswith((" ", "\t")):
            key = match.group(1)
            value = (match.group(2) or "").strip()
            meta[key] = _parse_value(value) if value else ""
        elif key is not None and raw.strip().startswith("- "):
            if not isinstance(meta.get(key), list):
                meta[key] = []
            meta[key].append(_unquote(raw.strip()[2:]))
    return meta


def _front_end(norm: str) -> int:
    end = norm.find("\n---", 3)
    while end != -1:
        if norm[end + 4:end + 5] in ("", "\n"):
            return end
        end = norm.find("\n---", end + 1)
    return -1


def split_front_matter(text: str) -> Tuple[Optional[Dict[str, Any]], str, int]:
    """``(meta, body, lines_before_body)``; ``meta`` is ``None`` when the text has no front matter."""
    norm = text.replace("\r\n", "\n")
    if norm.startswith("\ufeff"):
        norm = norm[1:]
    if not norm.startswith("---\n"):
        return None, norm, 0
    end = _front_end(norm)
    if end == -1:
        return None, norm, 0
    body_start = end + 5 if norm[end + 4:end + 5] == "\n" else len(norm)
    return parse_meta(norm[4:end]), norm[body_start:], norm[:body_start].count("\n")


def render_value(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(str(item) for item in value) + "]"
    text = str(value)
    if not text or text != text.strip() or re.search(r":\s|^[\[\]{}#&*!|>'\"%@`-]|\s#", text):
        return json.dumps(text, ensure_ascii=False)
    return text


def render_front_matter(meta: Dict[str, Any]) -> str:
    return "---\n" + "".join("%s: %s\n" % (key, render_value(value)) for key, value in meta.items()) + "---\n"


def set_front_matter_field(text: str, key: str, value: Any) -> str:
    """Return ``text`` with front-matter ``key`` set to ``value`` (added when missing); other lines are kept."""
    newline = "\r\n" if "\r\n" in text else "\n"
    norm = text.replace("\r\n", "\n")
    if not norm.startswith("---\n"):
        raise WfxError("the file has no front matter")
    end = _front_end(norm)
    if end == -1:
        raise WfxError("the front matter is not closed")
    lines = norm[4:end].split("\n") if norm[4:end] else []
    rendered = "%s: %s" % (key, render_value(value))
    out: List[str] = []
    replaced = False
    skipping = False
    for line in lines:
        match = KEY_RE.match(line)
        if match and not line.startswith((" ", "\t")):
            skipping = False
            if match.group(1) == key:
                out.append(rendered)
                replaced = True
                skipping = True
                continue
        elif skipping and (line.startswith((" ", "\t")) or line.strip().startswith("- ")):
            continue
        out.append(line)
    if not replaced:
        out.append(rendered)
    result = "---\n" + "\n".join(out) + norm[end:]
    return result if newline == "\n" else result.replace("\n", newline)


# --------------------------------------------------------------------------- sections

@dataclass
class Section:
    level: int
    title: str
    start: int      # index of the heading line
    body_end: int   # index of the next heading of any level (or the end): the direct body is (start, body_end)
    end: int        # index of the next heading of the same or a higher level (or the end): includes subsections


def clean_title(title: str) -> str:
    return " ".join(ANCHOR_RE.sub("", title).split())


def _norm(title: str) -> str:
    return clean_title(title).casefold()


def scan(lines: List[str]) -> Iterator[Tuple[int, str, bool]]:
    """``(index, line, in_fence)`` for every line; fenced code blocks never contain headings or facts."""
    fence: Optional[str] = None
    for index, line in enumerate(lines):
        match = FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker
                yield index, line, True
                continue
            if marker == fence:
                fence = None
                yield index, line, True
                continue
        yield index, line, fence is not None


def parse_sections(lines: List[str]) -> List[Section]:
    headings: List[Tuple[int, int, str]] = []
    for index, line, in_fence in scan(lines):
        if in_fence:
            continue
        match = HEADING_RE.match(line)
        if match:
            headings.append((index, len(match.group("hashes")), clean_title(match.group("title"))))
    sections: List[Section] = []
    for position, (index, level, title) in enumerate(headings):
        body_end = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        end = len(lines)
        for later, later_level, _ in headings[position + 1:]:
            if later_level <= level:
                end = later
                break
        sections.append(Section(level, title, index, body_end, end))
    return sections


def find_section(lines: List[str], heading: str) -> Section:
    """The section named ``heading`` (case-insensitive); ``A > B`` selects ``B`` inside ``A``."""
    chain = [part for part in (item.strip() for item in heading.split(">")) if part]
    if not chain:
        raise WfxError("empty heading")
    sections = parse_sections(lines)
    window = (0, len(lines))
    current: Optional[Section] = None
    parent_level = 0
    for step, name in enumerate(chain):
        candidates = [
            item for item in sections
            if _norm(item.title) == _norm(name) and window[0] <= item.start < window[1] and (step == 0 or item.level > parent_level)
        ]
        if not candidates:
            raise WfxError("heading not found: %r" % name)
        if len(candidates) > 1:
            raise WfxError("heading %r is ambiguous (%d matches); qualify it as 'Parent > Heading'" % (name, len(candidates)))
        current = candidates[0]
        window = (current.start + 1, current.end)
        parent_level = current.level
    assert current is not None
    return current


def has_section(text: str, heading: str) -> bool:
    try:
        find_section(text.replace("\r\n", "\n").split("\n"), heading)
        return True
    except WfxError:
        return False


def is_list_line(line: str) -> bool:
    return bool(LIST_RE.match(line))


def append_to_section(text: str, heading: str, addition: str) -> str:
    """Append ``addition`` at the end of the direct body of ``heading`` (before any subsection)."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.replace("\r\n", "\n").split("\n")
    section = find_section(lines, heading)
    insert_at = section.body_end
    while insert_at > section.start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    added = addition.strip("\n").split("\n")
    previous = lines[insert_at - 1] if insert_at - 1 > section.start else ""
    glue: List[str] = []
    if previous.strip():
        if not (is_list_line(previous) and is_list_line(added[0])):
            glue = [""]
    elif insert_at - 1 == section.start:
        glue = [""]
    block = glue + added
    following = lines[insert_at] if insert_at < len(lines) else None
    if following is not None and following.strip():
        block = block + [""]
    lines[insert_at:insert_at] = block
    result = "\n".join(lines)
    return result if newline == "\n" else result.replace("\n", newline)


def replace_section_body(text: str, heading: str, new_body: str) -> str:
    """Replace the direct body of ``heading`` (subsections are kept) with ``new_body``."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.replace("\r\n", "\n").split("\n")
    section = find_section(lines, heading)
    block = [""] + new_body.strip("\n").split("\n") + [""]
    lines[section.start + 1:section.body_end] = block
    result = "\n".join(lines)
    return result if newline == "\n" else result.replace("\n", newline)


def demote_headings(lines: List[str], levels: int = 1) -> List[str]:
    out: List[str] = []
    for _, line, in_fence in scan(lines):
        match = None if in_fence else HEADING_RE.match(line)
        if match:
            hashes = "#" * min(6, len(match.group("hashes")) + levels)
            out.append("%s %s" % (hashes, match.group("title")))
        else:
            out.append(line)
    return out


def drop_leading_title(lines: List[str], title: str) -> int:
    """Number of leading lines (the H1 equal to ``title`` and one blank line) a pack does not repeat."""
    index = 0
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index < len(lines):
        match = HEADING_RE.match(lines[index])
        if match and len(match.group("hashes")) == 1 and _norm(match.group("title")) == _norm(title):
            index += 1
            if index < len(lines) and not lines[index].strip():
                index += 1
            return index
    return 0


# --------------------------------------------------------------------------- facts

@dataclass
class Fact:
    id: str
    text: str
    line: int       # 1-based line number in the file
    section: str    # nearest heading above the fact ("" when none)


def extract_facts(text: str, line_offset: int = 0) -> List[Fact]:
    """Fact lines of ``text``; ``line_offset`` is the number of lines before ``text`` in its file."""
    facts: List[Fact] = []
    current = ""
    lines = text.replace("\r\n", "\n").split("\n")
    for index, line, in_fence in scan(lines):
        if in_fence:
            continue
        heading = HEADING_RE.match(line)
        if heading:
            current = clean_title(heading.group("title"))
            continue
        match = FACT_RE.match(line)
        if match:
            facts.append(Fact(match.group("id"), match.group("text"), line_offset + index + 1, current))
    return facts


def count_placeholders(text: str) -> int:
    return sum(1 for line in text.split("\n") if PLACEHOLDER in line)


def content_lines(body: str) -> List[str]:
    """Lines that carry content: not blank, not a heading, not inside an HTML comment, not inside a code fence."""
    lines = body.replace("\r\n", "\n").split("\n")
    kept: List[str] = []
    in_comment = False
    for _, line, in_fence in scan(lines):
        stripped = line.strip()
        if in_fence or not stripped:
            continue
        if in_comment:
            in_comment = "-->" not in stripped
            continue
        if stripped.startswith("<!--"):
            in_comment = "-->" not in stripped
            continue
        if HEADING_RE.match(line):
            continue
        kept.append(line)
    return kept


def is_unfilled(body: str) -> bool:
    """True for a template nobody completed: it has content lines and every one of them is a ``<FILL...>`` placeholder."""
    lines = content_lines(body)
    return bool(lines) and all(PLACEHOLDER in line for line in lines)


def bullets_under(text: str, heading_words: Tuple[str, ...]) -> List[str]:
    """List-item texts under every heading whose title contains one of ``heading_words`` (case-insensitive)."""
    lines = text.replace("\r\n", "\n").split("\n")
    found: List[str] = []
    for section in parse_sections(lines):
        if not any(word in section.title.casefold() for word in heading_words):
            continue
        for line in lines[section.start + 1:section.body_end]:
            if is_list_line(line):
                found.append(LIST_RE.sub("", line, count=1).strip())
    return found
