"""Antwortvertrag der Halte des Review-Musters, an denen der Mensch
entscheidet.

Der Mensch antwortet mit einem Ereignis, das aus dem Zustand führt.
Bei ``correct`` gibt er seine Entscheidung als ``decision_text`` mit;
die Folgeübergabe nennt ihn, statt auf den Bead zu verweisen. Die
Grenze des Texts ist die Rückmeldegrenze der Phase
(``[phase.feedback]``).
"""

from __future__ import annotations

import json

from ki_dev.flow.binding import BindingError, validate
from ki_dev.flow.model import Flow
from ki_dev.flow_ops.review.write_answer import (
    phase_feedback_limit,
    reject_null_characters,
)
from ki_dev.handoff.package import AnswerError

DECISION_TEXT = "decision_text"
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
    raw: str, schema: dict, what: str
) -> tuple[dict, str]:
    """Update und Ereignis der Entscheidung: ``decision_text`` immer,
    ``None`` ohne Text (ersetzt eine frühere Entscheidung). Die
    Diagnose nennt den Feldpfad, nie den Rohwert."""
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
    update = {DECISION_TEXT: value.get(DECISION_TEXT)}
    return update, str(value["event"])
