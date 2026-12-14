"""Filled Memory Bank entries used by the tests (the shipped templates are intentionally unfilled)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wfxlib import common, mb  # noqa: E402

RAW: Dict[str, str] = {
    "project-brief.md": """---
id: project-brief
title: Project brief
kind: core
summary: A small exporter used to demonstrate the loop.
tags: [overview]
updated: %(d)s
---
# Project brief

## Purpose

- [BRIEF-1] The project exports values as CSV text.

## Non-goals

- [BRIEF-2] No file or network output: callers receive a string.
""",
    "architecture.md": """---
id: architecture
title: Architecture
kind: core
summary: Modules of the exporter.
tags: [architecture, structure]
paths: [src/]
updated: %(d)s
---
# Architecture

## Overview

- [ARCH-1] One module per output format under src/.

## Modules

- [ARCH-2] The exporter lives in src/exporter.py and has no third-party imports.
""",
    "conventions.md": """---
id: conventions
title: Conventions
kind: core
summary: Conventions every change follows.
tags: [conventions]
updated: %(d)s
---
# Conventions

## Conventions

- [CONV-1] Plain functions, no classes for stateless transformations.

## Testing

- [CONV-2] Tests live in tests/ and run with unittest.

## Lessons learned

<!-- Appended through approved proposals. -->
""",
    "tech-stack.md": """---
id: tech-stack
title: Tech stack
kind: core
summary: Runtime and tooling.
tags: [stack]
updated: %(d)s
---
# Tech stack

## Runtime

- [STACK-1] Python 3.9 or newer, standard library only.
""",
    "safety.md": """---
id: safety
title: Safety and preservation
kind: safety
summary: Rules for every change.
tags: [safety]
updated: %(d)s
---
# Safety and preservation

## Constraints

- [SAFE-1] Standard library only.
- [SAFE-2] No production data in tests.

## Frozen paths

- `src/core.py`
- `vendor/`
""",
    "verification.md": """---
id: verification
title: Verification
kind: verification
summary: Deterministic checks.
tags: [verification]
updated: %(d)s
---
# Verification

## Regression suite

- [VER-1] Unit tests: `python -m unittest discover -s tests` -> exit code 0

## Narrow checks

- [VER-2] Import check: `python -c "import sys; sys.path.insert(0, 'src'); import exporter"` -> exit code 0
""",
    "glossary.md": """---
id: glossary
title: Glossary
kind: topic
summary: Domain terms such as CSV and delimiter.
tags: [glossary, csv]
updated: %(d)s
---
# Glossary

## Terms

- [GLOS-1] CSV - comma separated values, one row per line.
""",
    "progress.md": """---
id: progress
title: Progress
kind: volatile
summary: What is done and what is next.
tags: [status]
updated: %(d)s
---
# Progress

## Done

- Project skeleton created.

## In progress

- Nothing.

## Next

- CSV export.

## Known issues

- None.
""",
    "active-context.md": """---
id: active-context
title: Active context
kind: volatile
summary: Current focus.
tags: [status]
updated: %(d)s
---
# Active context

## Current focus

- Build the CSV exporter.

## Open questions

- None.

## Recent changes

- None.
""",
    "decisions/ADR-0001-csv-delimiter.md": """---
id: adr-0001
title: Comma is the CSV delimiter
kind: decision
summary: The exporter uses a comma as delimiter.
tags: [csv, decision]
status: accepted
date: %(d)s
updated: %(d)s
---
# Decision Record: Comma is the CSV delimiter

## Decision Point

Which delimiter does the exporter use?

## Options Evaluated

### Option A

- Comma: universal.

### Option B

- Semicolon: locale dependent.

## Chosen: Option A

- [ADR1-1] The exporter always uses a comma as delimiter.

## Reopen Condition

A consumer needs a different delimiter.
""",
}


def entries() -> Dict[str, str]:
    today = common.today()
    return {rel: text % {"d": today} for rel, text in RAW.items()}


def fill(root: Path, kb_dir: str = "memory-bank") -> Path:
    """Write the filled entries under ``root/kb_dir`` and regenerate the index; returns the Memory Bank folder."""
    target = Path(root) / kb_dir
    for rel, text in entries().items():
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    mb.write_index(mb.load_kb(root, kb_dir), apply=True)
    return target
