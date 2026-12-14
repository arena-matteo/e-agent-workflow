"""Contract schemas of the wfx sidecars and their validation (``jsonschema`` is needed to validate, as for ``wf``)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from wfxlib.common import WfxError

CONTRACTS_DIR = Path(__file__).resolve().parent.parent / "contracts"
KINDS = (
    "kb-index", "kb-pack", "kb-proposal", "kb-applied",
    "review-dossier", "review", "change-seed", "request-packet", "loop-event",
)

try:
    from jsonschema import Draft202012Validator
except ModuleNotFoundError:  # reported when a validation is attempted, never at import time
    Draft202012Validator = None  # type: ignore[assignment,misc]

_SCHEMAS: Dict[str, Dict[str, Any]] = {}


def jsonschema_available() -> bool:
    return Draft202012Validator is not None


def load_schema(kind: str) -> Dict[str, Any]:
    if kind not in KINDS:
        raise WfxError("unknown contract kind %r (known: %s)" % (kind, ", ".join(KINDS)))
    if kind not in _SCHEMAS:
        path = CONTRACTS_DIR / ("%s.schema.json" % kind)
        try:
            _SCHEMAS[kind] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise WfxError("cannot load the schema %s: %s" % (path, error)) from error
    return _SCHEMAS[kind]


def schema_errors(document: Any, kind: Optional[str] = None) -> List[str]:
    """JSON Schema findings for ``document`` (empty list = valid). ``WfxError`` when jsonschema is missing."""
    if Draft202012Validator is None:
        raise WfxError("jsonschema >=4.23.0 is required to validate wfx contracts (pip install -r requirements.txt)")
    if not isinstance(document, dict):
        return ["$: not a JSON object"]
    kind = kind or document.get("kind")
    if kind not in KINDS:
        return ["kind: %r is not a known wfx contract (known: %s)" % (kind, ", ".join(KINDS))]
    validator = Draft202012Validator(load_schema(kind))
    errors = sorted(validator.iter_errors(document), key=lambda error: [str(part) for part in error.absolute_path])
    return ["%s: %s" % (".".join(str(part) for part in error.absolute_path) or "$", error.message[:300]) for error in errors]


def require_valid(document: Any, kind: Optional[str] = None, what: str = "document") -> None:
    errors = schema_errors(document, kind)
    if errors:
        shown = "\n".join("  - %s" % item for item in errors[:12])
        more = "\n  - ... and %d more" % (len(errors) - 12) if len(errors) > 12 else ""
        raise WfxError("%s does not validate against the %s contract:\n%s%s" % (what, kind or document.get("kind"), shown, more))
