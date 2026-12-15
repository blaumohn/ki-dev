"""Verträge der Abflachung: Nachricht, Abschnitt, Bericht, Parameter.

Diagnosen nennen Datei, Zeile und Feldpfad, nie Rohwerte.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime

from jsonschema import Draft202012Validator

CLASSES = ("eigen", "fremdprosa", "technik", "unklar")
STAGES = ("1", "2")
SELF_QUOTE = "selbstzitat"
# Quellart einer Dateizeile (ki-dev-ablauf-urq.19.3).
FILE_ROLE = "datei"
MARK_KINDS = (
    "zaun",
    "zaun_offen",
    "huelle",
    "huelle_offen",
    "zitat_tag",
    "zitat_tag_offen",
    "zitat_absatz",
    "anfuehrung_lang",
    "anfuehrung_kurz",
    "anfuehrung_kurz_ohne_treffer",
)

_COUNT = {"type": "integer", "minimum": 0}
_ID = {"type": "string", "pattern": r"^[0-9]{6}T[0-9]{2}_.+#[0-9]+$"}
# Dateiverweis Pfad#L<von>-L<bis>, Pfad relativ zu workdir.
_FILE_REF = {
    "type": "string",
    "pattern": r"^[^#\s]+#L[1-9][0-9]*-L[1-9][0-9]*$",
}
_TALLY = {
    "type": "object",
    "additionalProperties": False,
    "required": ["anzahl", "zeichen"],
    "properties": {"anzahl": _COUNT, "zeichen": _COUNT},
}


def _table(keys: Iterable[str], value: Mapping) -> dict:
    keys = list(keys)
    return {
        "type": "object",
        "additionalProperties": False,
        "required": keys,
        "properties": dict.fromkeys(keys, value),
    }


MESSAGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kennung", "rolle", "position", "zeit", "text"],
    "properties": {
        "kennung": _ID,
        "rolle": {"enum": ["user", "assistant"]},
        "position": _COUNT,
        "zeit": {"type": ["string", "null"]},
        "text": {"type": "string"},
    },
}
SEGMENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "nachricht",
        "von",
        "bis",
        "klasse",
        "stufe",
        "quelle",
    ],
    "properties": {
        "nachricht": _ID,
        "von": _COUNT,
        "bis": _COUNT,
        "klasse": {"enum": list(CLASSES)},
        "stufe": {"enum": [int(stage) for stage in STAGES]},
        "quelle": {"anyOf": [_ID, _FILE_REF, {"type": "null"}]},
        "vermerk": {"const": SELF_QUOTE},
    },
}
REPORT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "nachrichten",
        "klassen",
        "stufen",
        "selbstzitate",
        "marken",
        "quellen",
        "eigen_ohne_treffer",
    ],
    "properties": {
        "nachrichten": _table(("user", "assistant"), _COUNT),
        "klassen": _table(CLASSES, _TALLY),
        "stufen": _table(STAGES, _TALLY),
        "selbstzitate": _TALLY,
        "marken": _table(MARK_KINDS, _COUNT),
        "quellen": _table(("sitzungen", "dateien", "gehalten"), _COUNT),
        "eigen_ohne_treffer": _TALLY,
    },
}
_POSITIVE = {"type": "integer", "minimum": 1}
INVENTORY_PARAMS_SCHEMA = {
    "type": "object",
    "required": ["snapshot"],
    "properties": {"snapshot": {"type": "string", "pattern": r"\S"}},
}
SEGMENTS_PARAMS_SCHEMA = _table(
    ("min_words", "shingle_words", "gap_words", "quote_min_words"),
    _POSITIVE,
) | {"additionalProperties": True}
SEGMENTS_PARAMS_SCHEMA["properties"]["gap_words"] = _COUNT
_GLOBS = {"type": "array", "items": {"type": "string", "minLength": 1}}
SEGMENTS_PARAMS_SCHEMA["required"] += [
    "sitzungen",
    "dateien",
    "blame_timeout_s",
]
SEGMENTS_PARAMS_SCHEMA["properties"] |= {
    "sitzungen": _GLOBS,
    "dateien": _GLOBS,
    "blame_timeout_s": _POSITIVE,
}

MESSAGE = Draft202012Validator(MESSAGE_SCHEMA)
SEGMENT = Draft202012Validator(SEGMENT_SCHEMA)
REPORT = Draft202012Validator(REPORT_SCHEMA)
INVENTORY_PARAMS = Draft202012Validator(INVENTORY_PARAMS_SCHEMA)
SEGMENTS_PARAMS = Draft202012Validator(SEGMENTS_PARAMS_SCHEMA)


class ContractError(ValueError):
    """Daten verletzen ihren Vertrag; die Meldung nennt nur Datei,
    Zeile und Feldpfade."""


def check(
    validator: Draft202012Validator,
    record: object,
    where: str,
) -> None:
    """``record`` prüfen; ``where`` ist Datei mit Zeile oder ein
    Feldpfad wie ``params.inventory``."""
    problems = sorted(
        {
            _field_path(where, error)
            for error in validator.iter_errors(record)
        }
    )
    if problems:
        raise ContractError("; ".join(problems))


def aware_time(message: Mapping) -> datetime:
    """Zeit einer Nachricht mit Zeitzone; fehlt sie oder ist sie
    ungültig, nennt der Fehler Kennung und Feld ``zeit``."""
    value = message["zeit"]
    if value is None:
        raise ContractError(f"{message['kennung']}: zeit fehlt")
    try:
        found = datetime.fromisoformat(value)
    except ValueError:
        found = None
    if found is None or found.tzinfo is None:
        raise ContractError(
            f"{message['kennung']}: zeit verletzt Format mit Zeitzone"
        )
    return found


def check_lines(
    validator: Draft202012Validator,
    records: Iterable[object],
    file: str,
) -> None:
    """Jede Zeile einer JSONL-Datei prüfen; Zeilen zählen ab 1."""
    for number, record in enumerate(records, start=1):
        check(validator, record, f"{file}: Zeile {number}")


def _field_path(where: str, error) -> str:
    return ", ".join(
        _join(where, path) + rule for path, rule in error_rules(error)
    )


def error_rules(error) -> list[tuple[list[str], str]]:
    """Feldpfade und Regel eines Fehlers; bei fehlenden Pflichtfeldern
    deren Namen, bei unbekannten nur die Regel, nie der Wert."""
    path = [str(part) for part in error.absolute_path]
    if error.validator == "required":
        return [
            ([*path, name], " fehlt")
            for name in error.validator_value
            if name not in error.instance
        ]
    if error.validator == "additionalProperties":
        return [(path, ": unbekanntes Feld")]
    return [(path, f": verletzt {error.validator}")]


def _join(where: str, path: list[str]) -> str:
    if not path:
        return where
    separator = "." if where.startswith("params") else ": "
    return where + separator + ".".join(path)
