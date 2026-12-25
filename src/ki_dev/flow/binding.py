"""Bindungsvertrag eines Ablaufs: welche Operation ein
Zustand nutzt, welche Laufdaten sie liest und welche Ereignisse sie
liefert. Reine Daten und JSON Schema; ausgeführt wird im Ausführer
(:mod:`ki_dev.runner.bound`)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from ki_dev.strict_schema import StrictValidator

NAME = {"type": "string", "pattern": r"^[A-Za-z_][A-Za-z_0-9]*$"}
EVENT = "event"
QUALIFIED = {
    "type": "string",
    "pattern": r"^[a-z_][a-z_0-9]*(\.[a-z_][a-z_0-9]*)*$",
}
PATH = {"type": "array", "items": NAME}
PROJECTION = {
    "type": "object",
    "propertyNames": NAME,
    "additionalProperties": PATH,
}
ParamValue = str | int | float | bool | list[str]
OpParams = dict[str, ParamValue]
PARAM_SCHEMA = {
    "anyOf": [
        {"type": ["string", "number", "boolean"]},
        {"type": "array", "items": {"type": "string"}},
    ],
}
PARAMS_SCHEMA = {
    "type": "object",
    "additionalProperties": PARAM_SCHEMA,
}
BINDING_SCHEMA = {
    "type": "object",
    "required": ["do", "input", "output"],
    "additionalProperties": False,
    "properties": {
        "do": QUALIFIED,
        "input": {"type": "array", "items": NAME},
        "output": {"oneOf": [NAME, PROJECTION]},
        "params": PARAMS_SCHEMA,
        "payload": PROJECTION,
        "role": NAME,
        "success": NAME,
        "events": {
            "type": "array",
            "items": NAME,
            "minItems": 1,
            "uniqueItems": True,
        },
    },
    "oneOf": [
        {"required": ["success"], "not": {"required": ["events"]}},
        {"required": ["events"], "not": {"required": ["success"]}},
    ],
    "if": {
        "required": ["do"],
        "properties": {"do": {"pattern": r"\."}},
    },
    "then": {"properties": {"params": {"not": {}}}},
}
BINDINGS_SCHEMA = {
    "type": "object",
    "propertyNames": NAME,
    "additionalProperties": BINDING_SCHEMA,
}


class BindingError(ValueError):
    """Ungültiger Vertrag, fehlende Bindung oder ungültiges Ergebnis."""


class OperationFailure(RuntimeError):
    """Vom Dienst gemeldetes technisches Scheitern einer Operation."""


def validate(
    value: object, schema: dict, where: str,
    *, property_paths: bool = False,
) -> None:
    errors = sorted(
        StrictValidator(schema).iter_errors(value),
        key=lambda e: list(map(str, e.absolute_path)),
    )
    if errors:
        error = errors[0]
        path = list(map(str, error.absolute_path))
        rule = error.validator
        if property_paths and rule == "required":
            path.append(next(
                name for name in error.validator_value
                if name not in error.instance
            ))
        elif property_paths and rule == "additionalProperties":
            known = error.schema.get("properties", {})
            patterns = error.schema.get("patternProperties", {})
            path.append(min(
                str(name) for name in error.instance
                if name not in known
                and not any(
                    re.search(regex, name) for regex in patterns
                )
            ))
        field = ".".join(path) or "$"
        raise BindingError(f"{where}.{field}: {rule}")


@dataclass(frozen=True)
class Binding:
    do: str
    input: tuple[str, ...]
    output: str | Mapping[str, list[str]]
    success: str | None = None
    events: tuple[str, ...] = ()
    payload: Mapping[str, list[str]] | None = None
    role: str | None = None
    params: OpParams | None = None

    @property
    def emitted(self) -> tuple[str, ...]:
        return (self.success,) if self.success else self.events


def parse_bindings(raw: object) -> dict[str, Binding]:
    validate(raw, BINDINGS_SCHEMA, "op")
    return {
        name: Binding(
            item["do"],
            tuple(item["input"]),
            item["output"],
            item.get("success"),
            tuple(item.get("events", ())),
            item.get("payload"),
            item.get("role"),
            item.get("params"),
        )
        for name, item in raw.items()
    }


@dataclass(frozen=True)
class OperationSpec:
    """Katalogeintrag: Funktion und JSON-Verträge ihrer Nutzdaten.

    Die Funktion erhält ausschließlich deklarierte Eingaben. Dienste
    werden beim Aufbau des Katalogs gebunden, nie über Laufzustände.
    """

    execute: Callable[..., object]
    input_schema: dict
    output_schema: dict
    normalize: Callable[[object], object] | None = None
    input_defaults: Mapping[str, Callable[[], object]] | None = None
    """Fehlende Eingaben einmal beim Laufstart erfassen (Wirkung).

    Der Runner persistiert sie vor dem ersten Turn. Bei resume werden
    die vorhandenen Laufdaten verwendet, keine neuen Defaults.
    """


def project(value: object, fields: Mapping[str, list[str]]) -> dict:
    """Explizite Feldpfade, keine Ausdrücke oder Auswertung von Code."""
    result = {}
    for name, path in fields.items():
        current = value
        for key in path:
            if not isinstance(current, Mapping) or key not in current:
                raise BindingError(f"output.{name}.{key}: fehlt")
            current = current[key]
        result[name] = current
    return result
