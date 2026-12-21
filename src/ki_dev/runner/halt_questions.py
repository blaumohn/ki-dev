"""Fragen eines Halts beim Menschen als Daten und die Antworten darauf.

Das Paket nennt im Zustand das Laufdatum mit den Fragen
(``halt_questions``). Die Kennung einer Frage ist ihre Nummer in der
Liste; Nummern und Vorschläge zählen ab 1. Das Gerüst prüft Form und
Bezug der Antworten; was sie und fehlende Nummern bedeuten, legt das
Paket fest. Meldungen nennen den Feldpfad, nie den Rohwert.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from ki_dev.flow.binding import EVENT, BindingError, validate
from ki_dev.flow.contract import Flow, FlowError, State
from ki_dev.runner.session_handoff import required_for

ANSWERS = "answers"
"""Antwortfeld und Laufdatum mit den Antworten auf die Fragen."""

_TEXT = {"type": "string", "minLength": 1, "pattern": r"\S"}
_COUNT = {"type": "integer", "minimum": 1}
_REFS = {
    "type": "array",
    "items": {
        "type": "object",
        "required": ["origin", "value"],
        "additionalProperties": False,
        "properties": {
            "origin": _TEXT, "value": _TEXT,
            "path": _TEXT, "line": _COUNT,
        },
        "dependentRequired": {"line": ["path"]},
    },
}
QUESTIONS_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "required": [
            "kind", "text", "refs", "suggestions", "free_text",
        ],
        "additionalProperties": False,
        "properties": {
            "kind": _TEXT,
            "text": _TEXT,
            "refs": _REFS,
            "suggestions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["text", "refs"],
                    "additionalProperties": False,
                    "properties": {"text": _TEXT, "refs": _REFS},
                },
            },
            "free_text": {"type": "boolean"},
        },
    },
}
ANSWERS_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "required": ["number"],
        "additionalProperties": False,
        "properties": {
            "number": _COUNT, "suggestion": _COUNT, "text": _TEXT,
        },
        "oneOf": [{"required": ["suggestion"]}, {"required": ["text"]}],
    },
}


def halt_questions(state: State, data: Mapping[str, object]) -> dict:
    """Fragen des Halts für Notiz und Status; ``{}`` ohne Deklaration.
    Ein fehlendes oder ungültiges Laufdatum ist ``questions_error``."""
    declared = state.halt_questions
    if declared is None:
        return {}
    name = declared["input"]
    schema = {
        "required": [name], "properties": {name: QUESTIONS_SCHEMA},
    }
    try:
        validate(data, schema, "Laufdaten", property_paths=True)
    except BindingError as exc:
        return {"questions_error": str(exc)}
    result = {"questions": data[name]}
    if "unanswered" in declared:
        result["unanswered"] = declared["unanswered"]
    return result


def check_answers(
    state: State, data: Mapping[str, object], answers: object
) -> None:
    """Antworten am Halt gegen seine Fragen prüfen (``ValueError``);
    ohne deklarierte Fragen gehört das Feld allein dem Paket."""
    if state.halt_questions is None:
        return
    where = f"Antwort in {state.id}.{ANSWERS}"
    validate(answers, ANSWERS_SCHEMA, where, property_paths=True)
    shown = halt_questions(state, data)
    if "questions_error" not in shown:
        _check_references(shown["questions"], answers, where)
    elif answers:
        raise ValueError(
            f"{where}: Fragen des Halts ungültig "
            f"({shown['questions_error']})"
        )


def _check_references(
    questions: Sequence[dict], answers: Iterable[dict], where: str
) -> None:
    """Jede Antwort nennt eine vorhandene Frage, keine zweimal, und
    einen vorhandenen Vorschlag oder erlaubten freien Text."""
    seen = set()
    for index, answer in enumerate(answers):
        # JSON Schema lässt als ganze Zahl auch 1.0 zu.
        number = int(answer["number"])
        if number > len(questions):
            raise ValueError(f"{where}.{index}.number: Frage unbekannt")
        if number in seen:
            raise ValueError(f"{where}.{index}.number: Frage doppelt")
        seen.add(number)
        question = questions[number - 1]
        if "text" in answer and not question["free_text"]:
            raise ValueError(
                f"{where}.{index}.text: freier Text nicht erlaubt"
            )
        if answer.get("suggestion", 0) > len(question["suggestions"]):
            raise ValueError(
                f"{where}.{index}.suggestion: Vorschlag unbekannt"
            )


def with_answers(
    schemas: Mapping[str, Mapping[str, object]], halts: Iterable[str]
) -> dict[str, Mapping[str, object]]:
    """Antwortschemata, in ``halts`` samt optionalem ``answers``; ein
    eigenes Feld des Pakets bleibt."""
    result = dict(schemas)
    for state in halts:
        properties = dict(schemas[state].get("properties", {}))
        properties.setdefault(ANSWERS, ANSWERS_SCHEMA)
        result[state] = {**schemas[state], "properties": properties}
    return result


def split_answers(
    raw: str, state: str, schema: Mapping[str, object]
) -> tuple[str, list]:
    """Antwort für den Vertrag ``schema`` des Pakets und die in ihrer
    Form geprüften Antworten, ohne Angabe ``[]``. Kennt der Vertrag
    ``answers`` nicht, fehlt es im ersten Teil. Was kein JSON-Objekt
    ist, bleibt unverändert; darüber urteilt der Vertrag."""
    try:
        value = json.loads(raw)
    except ValueError:
        return raw, []
    if not isinstance(value, dict) or ANSWERS not in value:
        return raw, []
    answers = value[ANSWERS]
    validate(
        answers, ANSWERS_SCHEMA, f"Antwort in {state}.{ANSWERS}",
        property_paths=True,
    )
    if ANSWERS in schema.get("properties", {}):
        return raw, answers
    del value[ANSWERS]
    return json.dumps(value), answers


def question_halts(flow: Flow) -> frozenset[str]:
    """Zustände, deren Halt Fragen als Daten trägt."""
    return frozenset(
        state.id for state in flow.states.values()
        if state.halt_questions is not None
    )


def check_answer_field(
    flow: Flow, schemas: Mapping[str, Mapping[str, object]]
) -> None:
    """Jeder Halt mit Fragen nimmt ``answers`` an und verlangt es bei
    keinem Ereignis (Ladefehler)."""
    for state in sorted(question_halts(flow)):
        where = f"{flow.name}.toml: state.{state}.halt_questions"
        schema = schemas.get(state, {})
        if ANSWERS not in schema.get("properties", {}):
            raise FlowError(f"{where}: Antwortschema ohne {ANSWERS}")
        for edge in flow.outgoing(state):
            if _requires_answers(schema, edge.event):
                raise FlowError(
                    f"{where}: Antwortschema verlangt {ANSWERS} bei "
                    f"{edge.event}"
                )


def _requires_answers(
    schema: Mapping[str, object], event: str
) -> bool:
    """Ob das Schema ``answers`` für ``event`` verlangt: über eine
    Bedingung am Ereignis, auch wenn sie weitere Felder nennt, oder
    schon für die Antwort, die nur das Ereignis enthält."""
    if ANSWERS in required_for(schema, event):
        return True
    errors = Draft202012Validator(schema).iter_errors({EVENT: event})
    return any(map(_demands_answers, errors))


def _demands_answers(error: ValidationError) -> bool:
    """Ob der Fehler nur mit ``answers`` zu beheben ist. Bei ``anyOf``
    und ``oneOf`` gilt das, wenn jeder Zweig, den das Ereignis nicht
    ausschließt, ``answers`` verlangt."""
    if error.validator == "required":
        return ANSWERS in error.validator_value
    if error.validator not in ("anyOf", "oneOf"):
        return False
    branches: dict[object, list[ValidationError]] = {}
    for cause in error.context:
        branch = cause.relative_schema_path[0]
        branches.setdefault(branch, []).append(cause)
    open_branches = [
        causes for causes in branches.values()
        if not any(EVENT in cause.absolute_path for cause in causes)
    ]
    return bool(open_branches) and all(
        any(map(_demands_answers, causes)) for causes in open_branches
    )
