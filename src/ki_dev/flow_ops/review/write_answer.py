"""Schreibantworten und CLI-Schemata aus den Kanten des Ablaufs."""

import json
from typing import cast

from jsonschema import Draft202012Validator

from ki_dev.flow.model import Flow
from ki_dev.handoff.boundary import feedback_limit
from ki_dev.handoff.package import AnswerError
from ki_dev.review_decision import DEFAULT_REVIEW_DETAIL_MAX_CHARS


def phase_feedback_limit(flow: Flow, state: str) -> int:
    limits = flow.phase_feedback.get(state.partition(".")[0], {})
    limit = limits.get(flow.state(state).kind, limits.get("write"))
    return feedback_limit() if limit is None else limit


def review_detail_limit(flow: Flow, state: str) -> int:
    """Grenze von ``detail`` im Review-Zustand ``state``:
    ``[phase.feedback] review`` seiner Phase, sonst der Standard des
    Antwortvertrags; nie die Grenze der Schreibrückmeldung."""
    limits = flow.phase_feedback.get(state.partition(".")[0], {})
    return limits.get("review", DEFAULT_REVIEW_DETAIL_MAX_CHARS)


def read_write(raw: str, schema: dict) -> tuple[dict, str]:
    """Update der Schreibantwort: ``feedback`` immer; ``None``, wenn
    die Antwort keine enthält (ersetzt eine frühere Rückmeldung). Die
    Entscheidung des Menschen bleibt für das nächste Review stehen;
    Übergaben an den Schreibagenten nennen sie nur an der Kante
    ``correct``."""
    value = read_json(raw, schema, "Schreibantwort")
    return (
        {"feedback": value.get("feedback")},
        value.get("event", "done"),
    )


def write_schema(
    flow: Flow, state: str, *, strict: bool = False
) -> dict:
    events = sorted({t.event for t in flow.outgoing(state)})
    feedback = {
        "type": ["string", "null"],
        "pattern": r"\S",
        "maxLength": phase_feedback_limit(flow, state),
    }
    properties = {"feedback": feedback, "event": {"enum": events}}
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
    }
    required_events = [
        event
        for event, rule in flow.write_events.items()
        if event in events and rule["feedback"] == "required"
    ]
    if strict:
        # Ereignisabhängige Pflichten prüft das Leseschema.
        return {**schema, "required": list(properties)}
    if not required_events:
        return schema
    return {
        **schema,
        "allOf": [
            {
                "if": {
                    "properties": {"event": {"const": event}},
                    "required": ["event"],
                },
                "then": {
                    "required": ["feedback"],
                    "properties": {
                        "feedback": {"type": "string"},
                    },
                },
            }
            for event in required_events
        ],
    }


def read_json(raw: str, schema: dict, what: str) -> dict:
    """JSON-Objekt nach ``schema``; Diagnose nennt Feld und Regel, nie
    den Rohwert."""
    if "\x00" in raw:
        raise AnswerError("Antwort abgeschnitten")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AnswerError(f"{what}: kein JSON ({exc.msg})") from exc
    reject_null_characters(value)
    for error in Draft202012Validator(schema).iter_errors(value):
        path = ".".join(map(str, error.absolute_path)) or "$"
        raise AnswerError(f"{what} ungültig: {path}: {error.validator}")
    return cast(dict, value)


def reject_null_characters(value: object) -> None:
    """Auch JSON-escapierte Nullzeichen sind ein Protokollfehler."""
    if isinstance(value, str) and "\x00" in value:
        raise AnswerError("Antwort abgeschnitten")
    if isinstance(value, dict):
        for key, item in value.items():
            reject_null_characters(key)
            reject_null_characters(item)
    if isinstance(value, list):
        for item in value:
            reject_null_characters(item)
