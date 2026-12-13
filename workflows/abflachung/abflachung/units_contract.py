"""Verträge der Einheiten: Zeile von ``einheiten.jsonl`` und Position
einer Menschnachricht mit Paketdatei."""

from __future__ import annotations

from jsonschema import Draft202012Validator

from .contract import _COUNT, _ID, CLASSES, SELF_QUOTE
from .units import AGENT

# Paketdateien heißen nach der Position mit sechs Stellen.
POSITION_DIGITS = 6

UNIT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["nachricht", "nr", "von", "bis", "klasse"],
    "properties": {
        "nachricht": _ID,
        "nr": {"type": "integer", "minimum": 1},
        "von": _COUNT,
        "bis": _COUNT,
        "klasse": {"enum": [*CLASSES, AGENT]},
        "vermerk": {"const": SELF_QUOTE},
    },
}
# Nur Menschnachrichten erhalten eine Paketdatei.
PACKAGE_POSITION_SCHEMA = {
    "if": {
        "type": "object",
        "properties": {"rolle": {"const": "user"}},
        "required": ["rolle"],
    },
    "then": {
        "properties": {"position": {"maximum": 10**POSITION_DIGITS - 1}}
    },
}

UNIT = Draft202012Validator(UNIT_SCHEMA)
PACKAGE_POSITION = Draft202012Validator(PACKAGE_POSITION_SCHEMA)
