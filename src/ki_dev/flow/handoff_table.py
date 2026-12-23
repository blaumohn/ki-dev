"""Tabelle ``[handoff]`` eines Ablaufs: eigene Basisgrenze der
Übergaben (``base_max_chars``).

Fehlt die Angabe, gilt die Grenze des Repos
(:func:`ki_dev.handoff_limit_config.resolve_base_limit`).
"""

from jsonschema import Draft202012Validator

from ki_dev.flow.contract import FlowError

HANDOFF_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "base_max_chars": {"type": "integer", "exclusiveMinimum": 0},
    },
}
_VALIDATOR = Draft202012Validator(HANDOFF_SCHEMA)
_LIMIT_RULE = "muss eine positive ganze Zahl sein"


def flow_base_max_chars(raw: dict) -> int | None:
    """Basisgrenze aus ``[handoff]`` des Ablaufs; ``None`` ohne
    Angabe. Läuft vor jedem Vergleich mit der Grenze, damit ein
    ungültiger Wert ein Ladefehler mit Feldpfad bleibt."""
    table = raw.get("handoff")
    if table is None:
        return None
    where = f"{raw.get('name')}.toml"
    error = next(iter(_VALIDATOR.iter_errors(table)), None)
    if error is not None:
        raise FlowError(f"{where}: {_diagnosis(error)}")
    value = table.get("base_max_chars")
    # JSON Schema akzeptiert 5000.0; der Vertrag verlangt int.
    if isinstance(value, float):
        raise FlowError(
            f"{where}: handoff.base_max_chars: {_LIMIT_RULE}"
        )
    return value


def _diagnosis(error) -> str:
    """Feldpfad und feste Regel, nie der Rohwert."""
    if error.validator == "additionalProperties":
        return "handoff: unbekannter Schlüssel"
    if list(error.absolute_path) == ["base_max_chars"]:
        return f"handoff.base_max_chars: {_LIMIT_RULE}"
    return "handoff: muss eine Tabelle sein"
