"""Validierung persistierter Verbrauchsbelege vor ihrer Übernahme."""

import math

from jsonschema import Draft202012Validator

from ki_dev.usage import CounterScope, UsageStatus
from ki_dev.usage_accounting import CATEGORIES

_TEXT = {
    "type": "string",
    "minLength": 1,
    "maxLength": 512,
    "pattern": r"^[^\x00-\x1f]+$",
    "allOf": [{"pattern": r"\S"}],
}
_OPTIONAL_TEXT = {"anyOf": [_TEXT, {"type": "null"}]}
_COUNT = {"type": "integer", "minimum": 0}
_TOKENS = {
    "type": "object",
    "required": list(CATEGORIES),
    "additionalProperties": False,
    "properties": {
        **dict.fromkeys(CATEGORIES, _COUNT),
        **dict.fromkeys(
            (
                "reasoning_output",
                "cache_creation_ephemeral_5m",
                "cache_creation_ephemeral_1h",
            ),
            {"anyOf": [_COUNT, {"type": "null"}]},
        ),
    },
}
_EVENT = {
    "type": "object",
    "required": [
        "provider",
        "source",
        "session_id",
        "request_id",
        "status",
        "counter_scope",
        "event_time",
        "tokens",
    ],
    "additionalProperties": False,
    "properties": {
        "provider": _TEXT,
        "source": _TEXT,
        **dict.fromkeys(
            (
                "schema_version",
                "cli_version",
                "requested_model",
                "confirmed_model",
                "session_id",
                "request_id",
            ),
            _OPTIONAL_TEXT,
        ),
        "status": {"enum": list(UsageStatus)},
        "counter_scope": {"enum": list(CounterScope)},
        "event_time": {"type": ["number", "null"]},
        "observed_at": {"type": ["number", "null"]},
        "tokens": {**_TOKENS, "type": ["object", "null"]},
    },
    "if": {"properties": {"status": {"const": UsageStatus.MEASURED}}},
    "then": {"properties": {"tokens": _TOKENS}},
}
_OBSERVATION = Draft202012Validator(
    {
        "type": "object",
        "required": [
            "schema_version",
            "event",
            "evidence_ref",
            "summary",
            "baseline",
        ],
        "additionalProperties": False,
        "$defs": {"event": _EVENT},
        "properties": {
            "schema_version": {"const": 1},
            "event": {"$ref": "#/$defs/event"},
            "evidence_ref": _TEXT,
            "summary": {"type": "boolean"},
            "baseline": {
                "if": {"type": "object"},
                "then": {"$ref": "#/$defs/event"},
                "else": {"type": "null"},
            },
        },
    }
)


def validate_usage_observation(record: object) -> None:
    errors = _OBSERVATION.iter_errors(record)
    error = next(errors, None)
    if error is not None:
        path = ".".join(map(str, error.absolute_path)) or "$"
        raise ValueError(f"Verbrauchsbeleg.{path}: {error.validator}")
    for key in ("event", "baseline"):
        event = record[key]
        if event is None:
            continue
        for field in ("event_time", "observed_at"):
            value = event.get(field)
            if (
                value is not None
                and not isinstance(value, int)
                and not math.isfinite(value)
            ):
                raise ValueError(
                    f"Verbrauchsbeleg.{key}.{field}: nicht endlich"
                )
