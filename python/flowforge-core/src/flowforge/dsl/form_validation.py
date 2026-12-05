"""Pure form value validation (M2 U2-2, T-11)."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from .form_spec import FormSpec, Field

FieldErrorCode = Literal[
    "required", "unknown_field", "type", "min", "max", "min_length",
    "max_length", "pattern", "enum", "format",
]


@dataclass(frozen=True)
class FieldError:
    field: str
    code: str
    message: str


def _is_empty(v) -> bool:
    return v is None or v == ""


def validate_form_values(spec: FormSpec, values: dict[str, Any]) -> list[FieldError]:
    errors: list[FieldError] = []
    field_ids = {f.id for f in spec.fields}
    field_map = {f.id: f for f in spec.fields}

    for f in spec.fields:
        v = values.get(f.id)
        if _is_empty(v):
            if f.required:
                errors.append(FieldError(f.id, "required", f"{f.id} is required"))
            continue
        # type-specific
        kind = f.kind
        if kind in ("text", "textarea"):
            if not isinstance(v, str):
                errors.append(FieldError(f.id, "type", f"{f.id} must be text"))
                continue
            val = f.validation or {}
            if "min_length" in val and len(v) < val["min_length"]:
                errors.append(FieldError(f.id, "min_length", f"{f.id} too short"))
            if "max_length" in val and len(v) > val["max_length"]:
                errors.append(FieldError(f.id, "max_length", f"{f.id} too long"))
            if "pattern" in val and re.fullmatch(val["pattern"], v) is None:
                errors.append(FieldError(f.id, "pattern", f"{f.id} invalid format"))
        elif kind == "number":
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                errors.append(FieldError(f.id, "type", f"{f.id} must be number"))
                continue
            val = f.validation or {}
            if "min" in val and v < val["min"]:
                errors.append(FieldError(f.id, "min", f"{f.id} below min"))
            if "max" in val and v > val["max"]:
                errors.append(FieldError(f.id, "max", f"{f.id} above max"))
        elif kind == "money":
            if not isinstance(v, dict):
                errors.append(FieldError(f.id, "format", f"{f.id} invalid money"))
                continue
            amt = v.get("amount")
            cur = v.get("currency")
            if not (isinstance(amt, str) and re.fullmatch(r"^-?\d+(\.\d{1,4})?$", amt)) or not (isinstance(cur, str) and re.fullmatch(r"^[A-Z]{3}$", cur)):
                errors.append(FieldError(f.id, "format", f"{f.id} invalid money"))
        elif kind == "date":
            if not isinstance(v, str):
                errors.append(FieldError(f.id, "type", f"{f.id} must be date string"))
                continue
            try:
                date.fromisoformat(v)
            except ValueError:
                errors.append(FieldError(f.id, "format", f"{f.id} invalid date"))
        elif kind == "datetime":
            if not isinstance(v, str):
                errors.append(FieldError(f.id, "type", f"{f.id} must be datetime string"))
                continue
            try:
                dt = datetime.fromisoformat(v)
                if dt.tzinfo is None:
                    errors.append(FieldError(f.id, "format", f"{f.id} must be tz-aware"))
            except ValueError:
                errors.append(FieldError(f.id, "format", f"{f.id} invalid datetime"))
        elif kind == "enum":
            opts = {o.v for o in f.options}
            if v not in opts:
                errors.append(FieldError(f.id, "enum", f"{f.id} not an option"))
        elif kind == "boolean":
            if not isinstance(v, bool):
                errors.append(FieldError(f.id, "type", f"{f.id} must be boolean"))
        elif kind in ("party_ref", "document_ref", "lookup"):
            if not (isinstance(v, str) and v != ""):
                errors.append(FieldError(f.id, "type", f"{f.id} must be non-empty string"))
        elif kind == "email":
            if not (isinstance(v, str) and re.fullmatch(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v)):
                errors.append(FieldError(f.id, "pattern", f"{f.id} invalid email"))
        elif kind == "phone":
            if not (isinstance(v, str) and re.fullmatch(r"^[+0-9 ()-]{4,}$", v)):
                errors.append(FieldError(f.id, "pattern", f"{f.id} invalid phone"))
        elif kind == "address":
            if not (isinstance(v, dict) and isinstance(v.get("line1"), str) and isinstance(v.get("city"), str) and isinstance(v.get("country"), str) and re.fullmatch(r"^[A-Z]{2}$", v.get("country", ""))):
                errors.append(FieldError(f.id, "format", f"{f.id} invalid address"))
        elif kind == "signature":
            if not isinstance(v, str) or not v.startswith("data:image/png;base64,"):
                errors.append(FieldError(f.id, "format", f"{f.id} invalid signature"))
                continue
            try:
                payload = v.split(",", 1)[1]
                raw = base64.b64decode(payload, validate=True)
                if len(raw) > 200 * 1024:
                    errors.append(FieldError(f.id, "format", f"{f.id} too large"))
            except Exception:
                errors.append(FieldError(f.id, "format", f"{f.id} invalid signature"))
        elif kind == "file":  # pragma: no branch
            if not (isinstance(v, str) and v != ""):
                errors.append(FieldError(f.id, "type", f"{f.id} must be non-empty string"))

    # unknown keys
    for k in values:
        if k not in field_ids:
            errors.append(FieldError(k, "unknown_field", f"{k} unknown"))

    return errors
