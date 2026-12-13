"""Verträge des Entwurfsstands: Stelle, Aussage, Delta, Stand.

Register (Art, Urheber, Bezugsart) stehen einmal hier. Befunde nennen
Operationsindex, Feldpfad und Kennung, nie Text.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import NamedTuple

from jsonschema import Draft202012Validator

from .contract import _ID, error_rules

KINDS = (
    "anforderung",
    "entscheidung",
    "vorschlag",
    "alternative",
    "begruendung",
    "beispiel",
    "bedingung",
    "offene_frage",
)
AUTHORS = ("mensch", "agent", "unbekannt")
RELATIONS = (
    "ergaenzt",
    "ersetzt",
    "widerspricht",
    "bedingt",
    "beispiel_fuer",
)
CHANGEABLE = ("text", "art", "urheber", "selbstzitat")

# Stellen je Operation: neue Stellen in der Nachricht des Deltas und
# kontext in älteren Nachrichten, jeweils als Schlüsselpfad.
NEW_PLACES = {
    "neu": ("aussage", "stellen"),
    "aendern": ("stellen",),
    "bereits_enthalten": ("nachweis",),
    "kein_inhalt": ("stellen",),
}
CONTEXT_PLACES = {
    "neu": ("aussage", "kontext"),
    "aendern": ("kontext",),
}
# Felder, die eine Aussage im Stand oder einen lokalen Schlüssel nennen.
TARGETS = {
    "aendern": ("ziel",),
    "bezug": ("quelle", "ziel"),
    "bereits_enthalten": ("ziel",),
}

_STATEMENT_ID = {"type": "string", "pattern": r"^A-[0-9]{4,}$"}
_KEY = {"type": "string", "pattern": r"\S", "not": _STATEMENT_ID}
_TARGET = {"anyOf": [_STATEMENT_ID, _KEY]}
_TEXT = {"type": "string", "pattern": r"\S"}
_COUNT = {"type": "integer", "minimum": 0}
_PLACE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["nachricht", "von", "bis"],
    "properties": {"nachricht": _ID, "von": _COUNT, "bis": _COUNT},
}
_PLACES = {"type": "array", "items": _PLACE, "minItems": 1}
_CONTEXT = {"type": "array", "items": _PLACE}


def _object(required: Mapping) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(required),
        "properties": dict(required),
    }


def _relation(target: Mapping) -> dict:
    return _object({"art": {"enum": list(RELATIONS)}, "ziel": target})


def _statement(
    relation_target: Mapping, stellen: Mapping, kontext: Mapping
) -> dict:
    return {
        "text": _TEXT,
        "art": {"enum": list(KINDS)},
        "urheber": {"enum": list(AUTHORS)},
        "selbstzitat": {"type": "boolean"},
        "stellen": stellen,
        "kontext": kontext,
        "bezug": {"type": "array", "items": _relation(relation_target)},
    }


def delta_schema(stellen: Mapping, kontext: Mapping) -> dict:
    """Delta mit ``stellen`` für neue Stellen und ``kontext`` für
    kontext; die Antwortform (``answer_contract``) setzt dort
    Einheitsnummern ein."""
    statement = _statement(_TARGET, stellen, kontext)
    changes = {
        "type": "object",
        "additionalProperties": False,
        "minProperties": 1,
        "properties": {name: statement[name] for name in CHANGEABLE},
    }
    operations = {
        "neu": {"schluessel": _KEY, "aussage": _object(statement)},
        "aendern": {
            "ziel": _TARGET,
            "felder": changes,
            "stellen": stellen,
            "kontext": kontext,
        },
        "bezug": {
            "quelle": _TARGET,
            "art": {"enum": list(RELATIONS)},
            "ziel": _TARGET,
        },
        "bereits_enthalten": {"ziel": _TARGET, "nachweis": stellen},
        "kein_inhalt": {"stellen": stellen, "grund": _TEXT},
    }
    # if/then je op statt oneOf: so nennt ein Fehler das betroffene
    # Feld.
    operation = {
        "type": "object",
        "required": ["op"],
        "properties": {"op": {"enum": list(operations)}},
        "allOf": [
            {
                "if": {
                    "properties": {"op": {"const": op}},
                    "required": ["op"],
                },
                "then": _object({"op": {"const": op}} | fields),
            }
            for op, fields in operations.items()
        ],
    }
    return _object(
        {
            "nachricht": _ID,
            "operationen": {
                "type": "array",
                "items": operation,
                "minItems": 1,
            },
        }
    )


DELTA_SCHEMA = delta_schema(_PLACES, _CONTEXT)
STAND_SCHEMA = _object(
    {
        "aussagen": {
            "type": "array",
            "items": _object(
                {"id": _STATEMENT_ID}
                | _statement(_STATEMENT_ID, _PLACES, _CONTEXT)
            ),
        }
    }
)
STATE_PARAMS_SCHEMA = {
    "type": "object",
    "required": ["deltas"],
    "properties": {"deltas": _TEXT},
}

DELTA = Draft202012Validator(DELTA_SCHEMA)
STAND = Draft202012Validator(STAND_SCHEMA)
STATE_PARAMS = Draft202012Validator(STATE_PARAMS_SCHEMA)


class Finding(NamedTuple):
    """Befund zu einem Delta; ``operation`` fehlt bei Befunden zum
    ganzen Delta."""

    operation: int | None
    path: str
    kennung: str | None
    rule: str

    def describe(self) -> str:
        where = (
            ""
            if self.operation is None
            else f"Operation {self.operation}: "
        )
        suffix = "" if self.kennung is None else f" ({self.kennung})"
        return f"{where}{self.path}{self.rule}{suffix}"


def schema_findings(
    validator: Draft202012Validator, record: object
) -> list[Finding]:
    """Schemafehler als Befunde mit Operationsindex und Feldpfad."""
    found = set()
    for error in validator.iter_errors(record):
        for path, rule in error_rules(error):
            index = (
                int(path[1])
                if len(path) > 1 and path[0] == "operationen"
                else None
            )
            found.add(
                Finding(index, ".".join(path) or "delta", None, rule)
            )
    return sorted(
        found,
        key=lambda f: (
            -1 if f.operation is None else f.operation,
            f.path,
            f.rule,
        ),
    )


def place_id(place: Mapping) -> str:
    """Stelle als ``Kennung:von-bis``."""
    return f"{place['nachricht']}:{place['von']}-{place['bis']}"


def places(
    delta: Mapping, table: Mapping[str, tuple[str, ...]]
) -> Iterator[tuple[int, str, Mapping]]:
    """Stellen der Operationen nach ``table`` mit Index und Feldpfad."""
    for index, operation in enumerate(delta["operationen"]):
        keys = table.get(operation["op"])
        if keys is None:
            continue
        value = operation
        for key in keys:
            value = value[key]
        for number, place in enumerate(value):
            path = ".".join(
                ["operationen", str(index), *keys, str(number)]
            )
            yield index, path, place
