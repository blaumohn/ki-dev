"""Antwortvertrag der Halte des Review-Musters, an denen der Mensch
entscheidet.

Der Mensch antwortet mit einem Ereignis, das aus dem Zustand führt.
Bei ``correct`` gibt er seine Entscheidung als ``decision_text`` mit;
die Folgeübergabe nennt ihn, statt auf den Bead zu verweisen. Die
Grenze des Texts ist die Rückmeldegrenze der Phase
(``[phase.feedback]``). Text und Halt (``decision_state``) bleiben in
den Laufdaten, bis das nächste Review antwortet; so erhält auch
dieses Review die Entscheidung.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import cast

from ki_dev.flow.binding import BindingError, validate
from ki_dev.flow.model import Flow
from ki_dev.flow_ops.review.write_answer import (
    phase_feedback_limit,
    reject_null_characters,
)
from ki_dev.handoff.package import AnswerError

DECISION_TEXT = "decision_text"
DECISION_STATE = "decision_state"
"""Halt, an dem der Mensch ``decision_text`` gab."""
CORRECT = "correct"
"""Ereignis, das den Schreibagenten mit der Entscheidung fortsetzt."""


def decision_schema(flow: Flow, state: str) -> dict:
    """Ereignis aus ``state`` und, mit Kante ``correct``, der
    Entscheidungstext: bei ``correct`` Pflicht, sonst verboten. Ohne
    Kante ``correct`` kennt das Schema das Feld nicht. Dasselbe Schema
    prüft die CLI, liefert die Antwortbeispiele und gilt beim Lesen."""
    events = sorted({t.event for t in flow.outgoing(state)})
    schema: dict = {
        "type": "object",
        "required": ["event"],
        "additionalProperties": False,
        "properties": {"event": {"enum": events}},
    }
    if CORRECT not in events:
        return schema
    schema["properties"][DECISION_TEXT] = {
        "type": "string",
        "pattern": r"\S",
        "maxLength": phase_feedback_limit(flow, state),
    }
    schema["allOf"] = [
        {
            "if": {
                "properties": {"event": {"const": CORRECT}},
                "required": ["event"],
            },
            "then": {"required": [DECISION_TEXT]},
            "else": {"properties": {DECISION_TEXT: {"not": {}}}},
        }
    ]
    return schema


def read_decision(
    raw: str, schema: dict, what: str, state: str
) -> tuple[dict, str]:
    """Update und Ereignis der Entscheidung am Halt ``state``:
    ``decision_text`` und ``decision_state`` immer, beide ``None``
    ohne Text (ersetzt eine frühere Entscheidung). Die Diagnose nennt
    den Feldpfad, nie den Rohwert."""
    if "\x00" in raw:
        raise AnswerError("Antwort abgeschnitten")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AnswerError(
            f"{what}: kein JSON ({exc.msg})"
        ) from exc
    reject_null_characters(value)
    try:
        validate(
            value, schema, f"{what} ungültig: $", property_paths=True
        )
    except BindingError as exc:
        raise AnswerError(str(exc)) from exc
    decision = value.get(DECISION_TEXT)
    if decision is None:
        return cleared_decision(), str(value["event"])
    update = {DECISION_TEXT: decision, DECISION_STATE: state}
    return update, str(value["event"])


def decision_input(data: Mapping[str, object]) -> dict:
    """Entscheidung und Halt aus den Laufdaten als Felder der
    Übergabeeingabe (``TurnInput``)."""
    return {
        DECISION_TEXT: cast(str | None, data.get(DECISION_TEXT)),
        DECISION_STATE: cast(str | None, data.get(DECISION_STATE)),
    }


def cleared_decision() -> dict:
    """Update, das die Entscheidung aus den Laufdaten löscht (nach der
    Antwort des Reviews, das sie erhielt)."""
    return {DECISION_TEXT: None, DECISION_STATE: None}
