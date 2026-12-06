"""Review-gate form spec mapping from an ai_call output schema (M7 U7-6)."""

from __future__ import annotations

from typing import Any

from flowforge.dsl.form_spec import Field, FormFieldOption, FormLayoutSection, FormSpec


def form_spec_from_output_schema(
    schema: dict[str, Any], *, spec_id: str, version: str = "1.0.0", title: str = "AI result review",
) -> FormSpec:
    """Map JSON Schema properties to form fields the reviewer can fill.

    ``string`` maps to ``text`` (``enum`` to ``enum`` with its options, and
    ``format: date`` to ``date``), ``number`` to ``number``, ``boolean`` to
    ``boolean``. Other types are rejected by ``AiCallSpec`` at load time.
    """
    required = set(schema.get("required") or [])
    fields: list[Field] = []
    for name, definition in (schema.get("properties") or {}).items():
        if not isinstance(definition, dict):
            continue
        kind = definition.get("type")
        options: list[FormFieldOption] = []
        if kind == "string" and definition.get("enum"):
            kind = "enum"
            options = [FormFieldOption(v=str(value)) for value in definition["enum"]]
        elif kind == "string" and definition.get("format") == "date":
            kind = "date"
        elif kind == "string":
            kind = "text"
        if kind not in ("text", "number", "boolean", "enum", "date"):
            continue
        fields.append(Field(
            id=name, kind=kind, label=name, required=name in required,
            options=options,
        ))
    return FormSpec(
        id=spec_id, version=version, title=title, fields=fields,
        layout=[FormLayoutSection(kind="section", title="Result", field_ids=[f.id for f in fields])],
    )


def validate_review_values(form_spec: FormSpec, values: dict[str, Any]) -> list[str]:
    """Return validation errors for reviewer-supplied values."""
    errors: list[str] = []
    for field in form_spec.fields:
        if field.required and field.id not in values:
            errors.append(f"missing:{field.id}")
        if field.id not in values:
            continue
        value = values[field.id]
        if field.kind == "number" and not isinstance(value, (int, float)):
            errors.append(f"type:{field.id}")
        if field.kind == "boolean" and not isinstance(value, bool):
            errors.append(f"type:{field.id}")
        if field.kind == "enum" and value not in {option.v for option in field.options}:
            errors.append(f"enum:{field.id}")
    return errors
