"""Nachweis aus dem Ledger, dass ein Aufruf keinen Turn begann.

Belegt ist er nur durch eine budgetierte Reservierung derselben
Operation, einen Abschluss mit ausdrücklichem ``started: false`` ohne
Verbrauch und keinen Verbrauchsbeleg. Jeder andere Stand ist ein
benannter Grund; nichts wird ersatzweise angenommen.
"""

from __future__ import annotations

import json

from jsonschema import Draft202012Validator

from ki_dev.run_store import RunStore

_SCHEMAS = {
    "start": {
        "type": "object", "required": ["metered", "operation"],
        "properties": {
            "metered": {"type": "boolean", "const": True},
            "operation": {"type": "string", "pattern": r"\S"},
        },
    },
    "result": {
        "type": "object", "required": ["started", "usage"],
        "properties": {
            "started": {"type": "boolean", "const": False},
            "usage": {"type": "null"},
        },
    },
}
_VALIDATORS = {
    suffix: Draft202012Validator(schema)
    for suffix, schema in _SCHEMAS.items()
}
_KIND = {"start": "Startdatei", "result": "Ergebnisdatei"}


def unstarted_blocker(
    store: RunStore, call_id: str, operation: str,
) -> str | None:
    """``None``, wenn belegt ist, dass kein Turn begann; sonst ein
    bereinigter Grund mit Datei und Feldpfad, ohne Rohwerte. Nur
    lesend; andere ``OSError`` als eine fehlende Datei gehen an den
    Aufrufer."""
    documents = {}
    for suffix in _SCHEMAS:
        name = f"calls/{call_id}-{suffix}.json"
        try:
            text = (store.run_dir / name).read_text(encoding="utf-8")
        except FileNotFoundError:
            return f"{_KIND[suffix]} {name} fehlt"
        try:
            document = json.loads(text)
        except ValueError:
            return f"{_KIND[suffix]} {name}: kein gültiges JSON"
        field = _violated_field(suffix, document)
        if field is not None:
            return f"{_KIND[suffix]} {name}: Feld {field} ungültig"
        documents[suffix] = document
    if documents["start"]["operation"] != operation:
        name = f"calls/{call_id}-start.json"
        return f"Startdatei {name}: fremde Operation"
    if store.load_usage(call_id):
        return f"Verbrauchsbeleg usage/{call_id} vorhanden"
    return None


def _violated_field(suffix: str, document: object) -> str | None:
    """Feldpfad der ersten Schemaverletzung; ``$`` für das Dokument."""
    errors = sorted(
        _VALIDATORS[suffix].iter_errors(document),
        key=lambda error: list(map(str, error.absolute_path)),
    )
    if not errors:
        return None
    error = errors[0]
    if error.absolute_path:
        return ".".join(map(str, error.absolute_path))
    if error.validator == "required" and isinstance(document, dict):
        return next(
            key for key in _SCHEMAS[suffix]["required"]
            if key not in document
        )
    return "$"
