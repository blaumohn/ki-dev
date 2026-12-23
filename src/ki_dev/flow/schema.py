"""Strukturschemata für Abläufe, Muster und Statecharts."""

from jsonschema import Draft202012Validator

from ki_dev.flow.binding import BINDINGS_SCHEMA, EVENT, NAME
from ki_dev.flow.contract import HISTORY, FlowError, Verdict
from ki_dev.flow.handoff_table import HANDOFF_SCHEMA
from ki_dev.flow.roles import ROLES_SCHEMA

_LOCAL = r"\./(?!.*\.\.)[A-Za-z0-9_][A-Za-z0-9_./-]*"

_TEXT = {"type": "string", "minLength": 1, "pattern": r"\S"}
# ``./PFAD`` relativ zur Ablaufdatei (Datei oder Paketverzeichnis)
# oder ein importierbarer Modulname.
_OPS = rf"^({_LOCAL}|[a-z_]+(\.[a-z_]+)*)$"
_ID = {"type": "string", "pattern": r"^[a-z_]+(\.[a-z_]+)?$"}
_NAME = {"type": "string", "pattern": r"^[A-Za-z_]+$"}
_NAMES = {"type": "array", "uniqueItems": True, "items": _NAME}
# Prüffrage-ID: eine Regel für die Schlüssel von ``[review_question]``
# und die Einträge der Auswahl; ob eine gewählte ID im Katalog steht,
# prüft validation.
_QUESTION_ID = {"type": "string", "pattern": r"^[A-Za-z0-9_]+$"}
_QUESTION_IDS = {
    "type": "array",
    "minItems": 1,
    "uniqueItems": True,
    "items": _QUESTION_ID,
}
_TEMPLATE = {"type": "string", "pattern": r"^[a-z]+(-[a-z]+)*$"}
def _input_origin(state: dict) -> dict:
    """Herkunft einer Eingabe: ein Zustand oder eine nicht leere Liste
    eindeutiger Zustände, kurz oder unter ``from``."""
    origin = {"oneOf": [state, {
        "type": "array", "minItems": 1, "uniqueItems": True,
        "items": state,
    }]}
    return {"oneOf": [origin, {
        "type": "object", "required": ["from", "optional"],
        "additionalProperties": False,
        "properties": {"from": origin, "optional": {"type": "boolean"}},
    }]}


_INPUTS = {
    "type": "object",
    "minProperties": 1,
    "propertyNames": {"pattern": _NAME["pattern"]},
    "additionalProperties": _input_origin(_ID),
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
_ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"const": "object"},
        "additionalProperties": {"const": False},
        "properties": {
            "type": "object",
            "propertyNames": {"not": {"const": EVENT}},
        },
    },
}
_HALT_QUESTIONS = {
    "type": "object",
    "required": ["input"],
    "additionalProperties": False,
    "properties": {"input": NAME, "unanswered": _TEXT},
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
        "finding_class": ["priority", "pass_effect"],
        "priority": ["finding_class"],
        "pass_effect": ["finding_class"],
        "review_question": ["finding_class"],
    },
    "properties": {
        "roles": ROLES_SCHEMA,
        "name": _ID,
        "templates": _ID,
        "ops": {"type": "string", "pattern": _OPS},
        "op": BINDINGS_SCHEMA,
        "handoff": HANDOFF_SCHEMA,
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
                "required": ["verdict", "text", "effect"],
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
                    "effect": _TEXT,
                },
            },
        },
        "pass_effect": _TEXT,
        "priority": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": _ID,
        },
        "review_question": {
            "type": "object",
            "minProperties": 1,
            "propertyNames": _QUESTION_ID,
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
        "model_tiers": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": _TEXT,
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
                    "purpose": {"enum": ["repair"]},
                    "actor": _TEXT,
                    "answer_schema": _ANSWER_SCHEMA,
                    "halt_questions": _HALT_QUESTIONS,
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
                                # Wert prüft validation (mit Zustand)
                                "session": {},
                                "assignment": _ID,
                                "context": _CONTEXT,
                                "require": _NAMES,
                                "questions": _QUESTION_IDS,
                                "input": _INPUTS,
                                "role": _NAME,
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

def _missing_key(error) -> str:
    """Erster fehlender Schlüssel einer dependentRequired-Regel."""
    for key, needed in error.validator_value.items():
        if key in error.instance:
            for name in needed:
                if name not in error.instance:
                    return name
    return "$"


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
        if detail == "dependentRequired":
            path = _missing_key(error)
        if (
            "phase" in error.absolute_path
            and "feedback" in error.absolute_path
        ):
            phase = raw["phase"][error.absolute_path[1]]
            detail += f"; Phase {phase.get('id', '?')}"
        raise FlowError(f"{where}: {path}: {detail}")


