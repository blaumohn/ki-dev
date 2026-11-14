"""Schreibantworten und CLI-Schemata aus den Kanten des Ablaufs."""

import json
from typing import cast

from jsonschema import Draft202012Validator

from ki_dev.flow.model import Flow
from ki_dev.step.boundary import feedback_limit
from ki_dev.step.package import AnswerError


def read_write(raw: str, schema: dict) -> tuple[dict, str]:
    value = read_json(raw, schema, "Schreibantwort")
    feedback = value.get("feedback")
    return (
        {} if feedback is None else {"feedback": feedback},
        value.get("event", "done"),
    )


def write_schema(
    flow: Flow, state: str, *, strict: bool = False
) -> dict:
    events = sorted({t.event for t in flow.outgoing(state)})
    feedback = {
        "type": ["string", "null"],
        "pattern": r"\S",
        "maxLength": feedback_limit(),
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
        # Vollständige Objekte je Ereignis halten die CLI-Form strict;
        # der Leser erlaubt weiterhin fehlendes event und feedback.
        return {
            **schema,
            "required": list(properties),
            "anyOf": [
                {
                    **schema,
                    "required": list(properties),
                    "properties": {
                        "event": {"const": event},
                        "feedback": {
                            **feedback,
                            "type": (
                                "string"
                                if event in required_events
                                else ["string", "null"]
                            ),
                        },
                    },
                }
                for event in events
            ],
        }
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
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AnswerError(f"{what}: kein JSON ({exc.msg})") from exc
    for error in Draft202012Validator(schema).iter_errors(value):
        path = ".".join(map(str, error.absolute_path)) or "$"
        raise AnswerError(f"{what} ungültig: {path}: {error.validator}")
    return cast(dict, value)
