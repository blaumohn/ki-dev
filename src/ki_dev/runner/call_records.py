"""Aufrufnachweise ``calls/<id>-start.json``, ``-result.json`` und
``-settlement.json`` laden.

Der Abschluss ``-settlement.json`` entsteht, wenn der Mensch einen
beendeten Aufruf mit unbekanntem Verbrauch abgleicht (Halt
``uncertain``). Er liegt nur neben einem Ergebnis, das unverändert
bleibt, und gilt an dessen Stelle (:func:`load_result`).

Einziger Vertrag dieser Nachweise. Pflicht ist nur, was Leser ohne
Ersatz lesen, damit alte Läufe lesbar bleiben; weitere Felder sind
erlaubt. ``usage`` bleibt ungeprüft: Ein ungültiger Inhalt ist eine
Lücke des Kostenbuchs, kein unlesbarer Lauf. Ebenso ohne Typ sind
``metered``, ``operation`` (mit ``group`` nur als Schlüssel brauchbar)
und ``started``: Ob sie belegen, dass kein Turn begann, prüft
:mod:`ki_dev.runner.call_proof`; ein anderer Wert hält den Halt,
``status`` und ``resume`` lesen den Lauf weiter.
"""

from __future__ import annotations

from dataclasses import MISSING, fields

from ki_dev.flow.binding import BindingError, validate
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.usage_accounting import (
    METADATA_TEXT,
    UsageAttribution,
    UsagePurpose,
    is_finite_number,
    started,
)

_NAME = {"type": "string", "pattern": r"\S"}
_KEY = {"type": ["string", "number", "boolean", "null"]}
_AMOUNT = {"type": "number", "minimum": 0}
_OPTIONAL_METADATA = {"anyOf": [METADATA_TEXT, {"type": "null"}]}
_ATTRIBUTION = {
    # Nicht in ``anyOf`` mit null: Fehler sollen das Feld nennen.
    "type": ["object", "null"],
    "required": [
        field.name for field in fields(UsageAttribution)
        if field.default is MISSING and field.default_factory is MISSING
    ],
    "additionalProperties": False,
    "properties": {
        **{
            field.name: _OPTIONAL_METADATA
            for field in fields(UsageAttribution)
        },
        "role": METADATA_TEXT,
        "purpose": {"enum": list(UsagePurpose)},
    },
}
_START = {
    "type": "object",
    "required": ["metered"],
    # Mit ``group`` ist ``operation`` ein Schlüssel der Gruppensummen.
    "if": {"required": ["group"]},
    "then": {
        "required": ["operation"],
        "properties": {"operation": _KEY},
    },
    "properties": {
        # Fehlt nur in Altdatensätzen.
        "seq": {"type": "integer", "minimum": 1},
        "provider": {"type": ["string", "null"]},
        "group": _NAME,
        "attribution": _ATTRIBUTION,
    },
}
_RESULT = {
    "type": "object",
    "properties": {
        "session_cost_usd": _AMOUNT,
        # Hinweis aus dem Werkzeugprotokoll, fehlt ohne Befund.
        "raw_sessions_read": {
            "type": "object",
            "required": ["count", "paths"],
            "additionalProperties": False,
            "properties": {
                "count": {"type": "integer", "minimum": 1},
                "paths": {
                    "type": "array", "minItems": 1, "items": _NAME,
                },
            },
        },
        "upper_bound": {
            "type": "object",
            "required": ["cost_usd"],
            "properties": {"cost_usd": _AMOUNT},
        },
    },
}


class RecordViolation(RunStoreError):
    """Vertragsverletzung eines Aufrufnachweises mit Datei und
    Feldpfad ``field``, ohne Werte."""

    def __init__(self, name: str, field: str, rule: str) -> None:
        super().__init__(
            f"ungueltiger Laufnachweis {name}: {field} ({rule})"
        )
        self.field = field


def load_start(store: RunStore, call_id: str) -> dict:
    """Geprüfter Startnachweis; ``RunStoreError``, wenn er fehlt oder
    nicht lesbar ist, ``RecordViolation`` gegen den Vertrag."""
    return _load(store, f"calls/{call_id}-start.json", _START)


def load_result(store: RunStore, call_id: str) -> dict:
    """Geltender Ergebnisnachweis: der Abschluss durch Abgleich, wenn
    er vorliegt, sonst das Ergebnis des Aufrufs. Fehler wie
    :func:`load_start`; sie nennen die gelesene Datei."""
    name = f"calls/{call_id}-settlement.json"
    if (store.run_dir / name).exists():
        return _load_completion(store, name)
    return load_call_result(store, call_id)


def load_call_result(store: RunStore, call_id: str) -> dict:
    """Ergebnis des Aufrufs selbst, ohne Blick auf einen Abschluss."""
    return _load_completion(store, f"calls/{call_id}-result.json")


def usage_unknown(start: dict, result: dict) -> bool:
    """Der budgetierte Aufruf begann, sein Verbrauch ist weder gemessen
    noch durch eine Obergrenze gebucht. Ein ungültiger Verbrauch ist
    nicht unbekannt."""
    return bool(
        start["metered"] and started(result)
        and result.get("usage") is None
        and "upper_bound" not in result
    )


def _load_completion(store: RunStore, name: str) -> dict:
    result = _load(store, name, _RESULT)
    _check_finite_amounts(name, result)
    return result


def read_record(store: RunStore, name: str) -> object:
    """Nachweis oder Beleg ``name`` relativ zum Laufordner lesen;
    ``RunStoreError`` nennt nur ``name`` und behält die Ursache."""
    try:
        return store._load_json(store.run_dir / name)
    except RunStoreError as exc:
        missing = isinstance(exc.__cause__, FileNotFoundError)
        problem = "Laufnachweis fehlt" if missing else (
            "ungueltiger Laufnachweis"
        )
        raise RunStoreError(f"{problem}: {name}") from exc.__cause__


def _load(store: RunStore, name: str, schema: dict) -> dict:
    document = read_record(store, name)
    try:
        validate(document, schema, name, property_paths=True)
    except BindingError as exc:
        # ``<name>.<feldpfad>: <regel>``, ohne Werte.
        field, _, rule = (
            str(exc).removeprefix(f"{name}.").rpartition(": ")
        )
        raise RecordViolation(name, field, rule) from None
    return document


def _check_finite_amounts(name: str, result: dict) -> None:
    """JSON Schema lässt ``NaN`` und ``Infinity`` als Zahl gelten."""
    amounts = {
        "session_cost_usd": result.get("session_cost_usd"),
        "upper_bound.cost_usd": result.get("upper_bound", {}).get(
            "cost_usd"
        ),
    }
    for field, value in amounts.items():
        if value is not None and not is_finite_number(value):
            raise RecordViolation(name, field, "finite")
