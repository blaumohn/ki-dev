"""Vertrag einer gespeicherten Referenz (Git- oder Dolt-Commit).

Eine Referenz ist ein Text mit Nicht-Leerraumzeichen oder ein Objekt
mit ``value`` und optionalem ``medium``, das dem erwarteten Medium
entspricht. Laufbasis, Rundenbasis und Driftbasis teilen ihn.
"""

from jsonschema import Draft202012Validator

_TEXT = {"type": "string", "pattern": r"\S"}


def _validator(medium: str) -> Draft202012Validator:
    return Draft202012Validator({"oneOf": [
        _TEXT,
        {
            "type": "object",
            "required": ["value"],
            "properties": {
                "value": _TEXT, "medium": {"const": medium},
            },
        },
    ]})


def ref_problems(value: object, medium: str, path: str) -> list[str]:
    """Diagnosen mit Feldpfad, ohne den geprüften Wert auszugeben."""
    if _validator(medium).is_valid(value):
        return []
    return [f"{path}: ungültige Referenz ({medium} erwartet)"]
