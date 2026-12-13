"""Antwortform der Abflachungsrolle und Übersetzung in ein Delta (rein).

Die Antwort hat die Form eines Deltas (``state_contract``), nennt aber
statt Stellen Einheitsnummern: neue Stellen als ``E``-Nummern der
eigenen Nachricht, ``kontext`` als ``K``-Nummern der vorigen
Agentennachricht. ``resolve_answer`` setzt je Nummer die Stelle der
Einheit ein und deckt nicht genannte eigene Einheiten aus Satzzeichen
mit ``kein_inhalt``. Befunde nennen Operationsindex und Feldpfad, nie
Text.
"""

from __future__ import annotations

import copy
import unicodedata
from collections.abc import Mapping, Sequence

from jsonschema import Draft202012Validator

from .state_contract import (
    CONTEXT_PLACES,
    NEW_PLACES,
    Finding,
    delta_schema,
    places,
    schema_findings,
)

_NUMBER = {"type": "integer", "minimum": 1}
ANSWER_SCHEMA = delta_schema(
    {"type": "array", "items": _NUMBER, "minItems": 1},
    {"type": "array", "items": _NUMBER},
)
ANSWER = Draft202012Validator(ANSWER_SCHEMA)

PUNCTUATION_REASON = "Satzzeichen"
# Zweifel oder Nachdruck: diese Einheiten deckt nur das Modell.
_MEANINGFUL = "?!"


def resolve_answer(
    answer: object,
    einheiten: Sequence[Mapping],
    nachricht: Mapping,
    vorige: Mapping | None,
) -> tuple[dict | None, list[Finding]]:
    """Delta mit Codepunkt-Stellen zu ``answer`` und die Befunde; bei
    Befunden kein Delta. ``einheiten`` sind Zeilen aus
    ``einheiten.jsonl``, ``vorige`` ist die vorige Agentennachricht."""
    findings = schema_findings(ANSWER, answer)
    if findings:
        return None, findings
    own = _places(einheiten, nachricht)
    context = None if vorige is None else _places(einheiten, vorige)
    delta = copy.deepcopy(answer)
    findings = [
        *_resolve(delta, NEW_PLACES, own, ": unbekannte Einheit"),
        *_resolve_context(delta, context),
    ]
    if findings:
        return None, findings
    remainder = _punctuation_places(answer, einheiten, nachricht, own)
    if remainder:
        delta["operationen"].append(
            {
                "op": "kein_inhalt",
                "stellen": remainder,
                "grund": PUNCTUATION_REASON,
            }
        )
    return delta, []


def _places(
    einheiten: Sequence[Mapping], message: Mapping
) -> dict[int, dict]:
    """Stellen der Einheiten von ``message`` nach Nummer."""
    return {
        unit["nr"]: {
            "nachricht": unit["nachricht"],
            "von": unit["von"],
            "bis": unit["bis"],
        }
        for unit in einheiten
        if unit["nachricht"] == message["kennung"]
    }


def _resolve(
    delta: dict,
    table: Mapping[str, tuple[str, ...]],
    known: Mapping[int, dict],
    rule: str,
) -> list[Finding]:
    """Nummern unter den Schlüsselpfaden von ``table`` durch Stellen
    aus ``known`` ersetzen; unbekannte Nummern sind Befunde."""
    findings = []
    for index, path, number in list(places(delta, table)):
        if number in known:
            _number_list(delta, path)[int(path.rsplit(".", 1)[1])] = (
                dict(known[number])
            )
        else:
            findings.append(Finding(index, path, None, rule))
    return findings


def _resolve_context(
    delta: dict, context: Mapping[int, dict] | None
) -> list[Finding]:
    if context is not None:
        return _resolve(
            delta, CONTEXT_PLACES, context, ": unbekannte Einheit"
        )
    return _resolve(
        delta, CONTEXT_PLACES, {}, ": keine vorige Agentennachricht"
    )


def _number_list(delta: dict, path: str) -> list:
    """Liste, in der das Element ``path`` steht."""
    value = delta
    for key in path.split(".")[:-1]:
        value = (
            value[int(key)] if isinstance(value, list) else value[key]
        )
    return value


def _punctuation_places(
    answer: Mapping,
    einheiten: Sequence[Mapping],
    nachricht: Mapping,
    own: Mapping[int, dict],
) -> list[dict]:
    """Stellen eigener Einheiten nur aus Satzzeichen ohne ``?`` und
    ``!``, die keine Operation nennt."""
    named = {number for _, _, number in places(answer, NEW_PLACES)}
    text = nachricht["text"]
    return [
        dict(own[unit["nr"]])
        for unit in einheiten
        if unit["nachricht"] == nachricht["kennung"]
        and unit["klasse"] == "eigen"
        and unit["nr"] not in named
        and _only_punctuation(text[unit["von"] : unit["bis"]])
    ]


def _only_punctuation(wording: str) -> bool:
    return all(
        char.isspace()
        or (
            unicodedata.category(char).startswith("P")
            and char not in _MEANINGFUL
        )
        for char in wording
    )
