"""Strukturschemata für Abläufe, Muster und Statecharts."""

from jsonschema import Draft202012Validator

from ki_dev.flow.binding import BINDINGS_SCHEMA
from ki_dev.flow.contract import HISTORY, FlowError, Verdict
from ki_dev.flow.feedback import FEEDBACK_SCHEMA

_LOCAL = r"\./(?!.*\.\.)[A-Za-z0-9_][A-Za-z0-9_./-]*"

_BEADS = {"enum": ["none", "read", "write"]}

_TEXT = {"type": "string", "minLength": 1, "pattern": r"\S"}
# ``./PFAD`` relativ zur Ablaufdatei (Datei oder Paketverzeichnis)
# oder ein importierbarer Modulname.
_OPS = rf"^({_LOCAL}|[a-z_]+(\.[a-z_]+)*)$"
_ID = {"type": "string", "pattern": r"^[a-z_]+(\.[a-z_]+)?$"}
_NAME = {"type": "string", "pattern": r"^[A-Za-z_]+$"}
_NAMES = {"type": "array", "uniqueItems": True, "items": _NAME}
_TEMPLATE = {"type": "string", "pattern": r"^[a-z]+(-[a-z]+)*$"}
_INPUTS = {
    "type": "object",
    "minProperties": 1,
    "propertyNames": {"pattern": _NAME["pattern"]},
    "additionalProperties": _ID,
}
_CONTEXT = {
    "type": "array",
    "minItems": 1,
    "items": {
        "type": "object",
        "required": ["use"],
        "additionalProperties": False,
        "properties": {"use": _NAME},
    },
}
_GUARDS = {
    "type": "array",
    "minItems": 1,
    "items": {"type": "string", "pattern": r"^!?[A-Za-z_]+$"},
}

_SCHEMA = {
    "type": "object",
    "required": [
        "name",
        "start",
        "final",
        "vocabulary",
        "state",
        "transition",
    ],
    "additionalProperties": False,
    "dependentRequired": {
        "finding_class": ["priority"],
        "priority": ["finding_class"],
        "review_question": ["finding_class"],
    },
    "properties": {
        "name": _ID,
        "templates": _ID,
        "ops": {"type": "string", "pattern": _OPS},
        "op": BINDINGS_SCHEMA,
        "start": _ID,
        "final": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": _ID,
        },
        "vocabulary": {
            "type": "object",
            "required": ["kinds", "events"],
            "additionalProperties": False,
            "properties": {
                "kinds": {**_NAMES, "minItems": 1},
                "events": {**_NAMES, "minItems": 1},
                "guards": _NAMES,
                "actions": _NAMES,
                "escalations": _NAMES,
                "operations": _NAMES,
                "context": _NAMES,
            },
        },
        "required": {
            "type": "object",
            "additionalProperties": _NAMES,
        },
        "write_event": {
            "type": "object",
            "propertyNames": _NAME,
            "additionalProperties": {
                "type": "object",
                "required": ["feedback"],
                "additionalProperties": False,
                "properties": {"feedback": {"enum": ["required"]}},
            },
        },
        "finding_class": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": {
                "type": "object",
                "required": ["verdict", "text"],
                "additionalProperties": False,
                "properties": {
                    "verdict": {
                        "enum": [
                            Verdict.CHANGES,
                            Verdict.NEEDS_DECISION,
                            Verdict.ESCALATE,
                        ]
                    },
                    "text": _TEXT,
                },
            },
        },
        "priority": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": _ID,
        },
        "review_question": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": {
                "type": "object",
                "required": ["text"],
                "additionalProperties": False,
                "properties": {"text": _TEXT},
            },
        },
        "criteria_markers": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": _ID,
        },
        "state": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["id", "kind"],
                "additionalProperties": False,
                "properties": {
                    "id": _ID,
                    "kind": _NAME,
                    "actor": _TEXT,
                    "operation": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "required": ["do"],
                            "additionalProperties": False,
                            "properties": {
                                "do": _NAME,
                                "cond": _GUARDS,
                                "template": _TEMPLATE,
                                "turn_key": _ID,
                                "context": _CONTEXT,
                                "require": _NAMES,
                                "input": _INPUTS,
                                "role": _NAME,
                                "beads": _BEADS,
                                "repeatable": {"type": "boolean"},
                                "failure": _NAME,
                            },
                        },
                    },
                },
            },
        },
        "transition": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["source", "event", "target"],
                "additionalProperties": False,
                "properties": {
                    "source": {
                        "anyOf": [
                            _ID,
                            {
                                "type": "array",
                                "minItems": 1,
                                "uniqueItems": True,
                                "items": _ID,
                            },
                        ],
                    },
                    "event": _NAME,
                    "target": {
                        "anyOf": [_ID, {"const": HISTORY}],
                    },
                    "cond": _GUARDS,
                    "actions": {**_NAMES, "minItems": 1},
                    "escalation": _NAME,
                    "hint": _TEXT,
                    "template": _TEMPLATE,
                    "turn_key": _ID,
                    "context": _CONTEXT,
                    "input": _INPUTS,
                },
                "dependentRequired": {"context": ["template"]},
            },
        },
    },
}
_VALIDATOR = Draft202012Validator(_SCHEMA)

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
    "additionalProperties": {"type": "string", "pattern": r"^[a-z_]+$"},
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
        "pattern": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "extends": _NAME,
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
                    "input": {
                        "type": "object",
                        "additionalProperties": _LOCAL_INPUTS,
                    },
                    "beads": {
                        "type": "object",
                        "additionalProperties": _BEADS,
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
                "name",
                "ops",
                "op",
                "finding_class",
                "write_event",
                "priority",
                "review_question",
                "criteria_markers",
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


def _check_schema(
    raw: object, validator: Draft202012Validator = _VALIDATOR
) -> None:
    errors = sorted(
        validator.iter_errors(raw), key=lambda e: list(e.absolute_path)
    )
    if errors:
        error = errors[0]
        name = raw.get("name") if isinstance(raw, dict) else None
        where = f"{name}.toml" if isinstance(name, str) else "Ablauf"
        path = ".".join(map(str, error.absolute_path)) or "$"
        detail = error.validator
        if (
            "phase" in error.absolute_path
            and "feedback" in error.absolute_path
        ):
            phase = raw["phase"][error.absolute_path[1]]
            detail += f"; Phase {phase.get('id', '?')}"
        if "beads" in error.absolute_path and error.validator == "enum":
            detail += f" (Beads-Zugriff {error.instance!r})"
            if "phase" in error.absolute_path:
                phase = raw["phase"][error.absolute_path[1]]
                detail += f"; Phase {phase['id']}"
        raise FlowError(f"{where}: {path}: {detail}")


