"""Schemata für Muster, Phasen und Statecharts."""

from jsonschema import Draft202012Validator

from ki_dev.flow.feedback import FEEDBACK_SCHEMA
from ki_dev.flow.roles import ROLES_SCHEMA
from ki_dev.flow.schema import (
    _CONTEXT,
    _ID,
    _INPUTS,
    _NAME,
    _NAMES,
    _QUESTION_IDS,
    _SCHEMA,
    _TEMPLATE,
    _TEXT,
    _input_origin,
)

# Muster und Phasen (vor der Expansion geprüft). Ein Musterzustand
# trägt ``local`` statt ``id``; Kanten nennen lokale Namen, ``@next``
# oder globale Zustände.
_STATE_ITEM = _SCHEMA["properties"]["state"]["items"]
_TRANSITION_ITEM = _SCHEMA["properties"]["transition"]["items"]
_PATTERN_STATE = {
    **_STATE_ITEM,
    "required": ["local", "kind"],
    "properties": {
        **{
            k: v
            for k, v in _STATE_ITEM["properties"].items()
            if k != "id"
        },
        "local": _NAME,
    },
}
# Herkunft im Muster: lokaler Zustand oder globaler Zustand.
_LOCAL_INPUTS = {
    **_INPUTS,
    "additionalProperties": _input_origin(
        {"type": "string", "pattern": r"^[a-z_]+$"}
    ),
}
_PATTERN_TRANSITION = {
    **_TRANSITION_ITEM,
    "properties": {
        **_TRANSITION_ITEM["properties"],
        "input": _LOCAL_INPUTS,
        "source": _NAME,
        "target": {"type": "string", "pattern": r"^@?[a-z_]+$"},
        "template": {
            "type": "string",
            "pattern": r"^@?[a-z]+(-[a-z]+)*$",
        },
    },
}
_PATTERN_SCHEMA = {
    "type": "object",
    "properties": {
        "roles": ROLES_SCHEMA,
        "pattern": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "extends": _NAME,
                    "entry": _NAME,
                    "globals": _NAMES,
                    "state": {"type": "array", "items": _PATTERN_STATE},
                    "transition": {
                        "type": "array",
                        "items": _PATTERN_TRANSITION,
                    },
                },
            },
        },
        "phase": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "use"],
                "additionalProperties": False,
                "properties": {
                    "id": _NAME,
                    "use": _NAME,
                    "next": _ID,
                    "feedback": FEEDBACK_SCHEMA,
                    "operation": {
                        "type": "object",
                        "additionalProperties": _NAME,
                    },
                    "actor": {
                        "type": "object",
                        "additionalProperties": _TEXT,
                    },
                    "template": {
                        "type": "object",
                        "additionalProperties": _TEMPLATE,
                    },
                    "context": {
                        "type": "object",
                        "additionalProperties": _CONTEXT,
                    },
                    "require": {
                        "type": "object",
                        "additionalProperties": _NAMES,
                    },
                    "questions": {
                        "type": "object",
                        "additionalProperties": _QUESTION_IDS,
                    },
                    "input": {
                        "type": "object",
                        "additionalProperties": _LOCAL_INPUTS,
                    },
                    "role": {
                        "type": "object",
                        "additionalProperties": _NAME,
                    },
                    "hint": {
                        "type": "object",
                        "additionalProperties": {
                            "type": "object",
                            "additionalProperties": _TEXT,
                        },
                    },
                },
            },
        },
    },
    "dependentRequired": {"phase": ["pattern"]},
}
_PATTERN_VALIDATOR = Draft202012Validator(_PATTERN_SCHEMA)

# Ablauf mit [statechart]: Fachschicht je Zustand unter [state.<id>];
# Zustände und Kanten prüft das Schema der Bibliothek.
_CHART_SCHEMA = {
    "type": "object",
    "required": ["name", "vocabulary", "state", "statechart"],
    "additionalProperties": False,
    "dependentRequired": _SCHEMA["dependentRequired"],
    "properties": {
        **{
            key: _SCHEMA["properties"][key]
            for key in (
                "roles",
                "name",
                "ops",
                "op",
                "handoff",
                "finding_class",
                "write_event",
                "priority",
                "pass_effect",
                "review_question",
                "criteria_markers",
                "model_tiers",
            )
        },
        "vocabulary": {
            "type": "object",
            "required": ["kinds"],
            "additionalProperties": False,
            "properties": {"kinds": {**_NAMES, "minItems": 1}},
        },
        "state": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": {
                **_STATE_ITEM,
                "required": ["kind"],
                "properties": {
                    key: value
                    for key, value in _STATE_ITEM["properties"].items()
                    if key != "id"
                },
            },
        },
        "statechart": {"type": "object"},
    },
}
_CHART_VALIDATOR = Draft202012Validator(_CHART_SCHEMA)


