"""Verweigerte Werkzeugaufrufe im ``result`` der Claude-CLI.

Gelesen wird nur ``tool_name``. Weitere Felder eines Eintrags sind
erlaubt, werden aber nie gelesen oder ausgegeben, insbesondere nicht
``tool_input``: Es kann Befehle oder Dateiinhalte enthalten.
"""

from __future__ import annotations

from jsonschema import Draft202012Validator

_SCHEMA = {
    "type": "object",
    "properties": {
        "permission_denials": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["tool_name"],
                "properties": {
                    "tool_name": {"type": "string", "pattern": r"\S"},
                },
            },
        },
    },
}
_VALIDATOR = Draft202012Validator(_SCHEMA)


def denied_tools(value: dict) -> tuple[str, ...]:
    """Namen der verweigerten Werkzeuge in der Reihenfolge ihres ersten
    Auftretens, ohne Dubletten; ``()``, wenn das Feld fehlt oder leer
    ist. Ein Vertragsverstoß wird ``ValueError`` mit Feldpfad, ohne
    Rohwerte."""
    errors = sorted(
        _VALIDATOR.iter_errors(value),
        key=lambda error: list(map(str, error.absolute_path)),
    )
    if errors:
        raise ValueError(
            f"permission_denials ungültig: {_field_path(errors[0])}"
        )
    entries = value.get("permission_denials", [])
    return tuple(dict.fromkeys(entry["tool_name"] for entry in entries))


def _field_path(error) -> str:
    path = list(map(str, error.absolute_path))
    if error.validator == "required":
        path.append("tool_name")
    return "/".join(path)
