"""Schnittstelle zwischen Ausführer und Paket-Ops.

Das Modul ``ops`` des Ablaufs bestimmt mit ``package_ops(flow)`` die
Katalogoperationen, die Deutung der Antworten und die zusätzlichen
Eingaben für Übergaben. Fehlt diese Funktion, gilt
der Standard-Paketvertrag: die Ops des Musterkatalogs oder
:class:`EventOps`, ergänzt um die Funktionen des Moduls
(:mod:`ki_dev.handoff.package_functions`).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import ModuleType
from typing import Protocol

from jsonschema.exceptions import SchemaError

from ki_dev.flow.binding import (
    EVENT,
    BindingError,
    OperationSpec,
    ParamValue,
    validate,
)
from ki_dev.flow.contract import State
from ki_dev.flow.model import Flow, FlowError, Transition
from ki_dev.flow.package import import_ops
from ki_dev.flow.roles import role_of
from ki_dev.flow.schema_patterns import check_patterns
from ki_dev.handoff.options import (
    NO_PREFLIGHT_OPTIONS,
    PreflightRequest,
)
from ki_dev.handoff.package_functions import (
    PackageFunction,
    module_location,
    package_functions,
)
from ki_dev.ops.checks.preflight import CommandSpec
from ki_dev.ops.checks.preflight_config import CommandRunner
from ki_dev.ops.checks.recheck import Recheck
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.turn_input import TurnInput
from ki_dev.ops.git.finalizer import Finalizer
from ki_dev.runner.halt_questions import (
    ANSWERS,
    check_answer_field,
    question_halts,
    split_answers,
    with_answers,
)
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.limits import EMPTY_FLOW_SCHEMA
from ki_dev.runner.protocol import RunModel
from ki_dev.strict_schema import StrictValidator


class AnswerError(ValueError):
    """Eine Antwort verletzt den Vertrag ihres Zustands (Exit 2),
    ohne Rohwerte."""


@dataclass(frozen=True)
class Call:
    """Eingaben dieses Aufrufs: Bead, Vorlaufoptionen und manuelle
    Position mit Antwortstatus; ohne Position ist es ein Runner-Lauf.
    """

    issue: BeadInput
    preflight: PreflightRequest = NO_PREFLIGHT_OPTIONS
    position: str | None = None
    answered: bool = False
    finalizer: Finalizer | None = None
    checks: tuple[CommandSpec, ...] | None = None
    command_runner: CommandRunner | None = None
    recheck: Recheck | None = None


class PackageOps(Protocol):
    """Ops eines Pakets für Ausführung und Übergaben."""

    model: type[RunModel]
    """Wächter und Aktionen des Ablaufs."""

    flow_limits: Mapping[str, object]
    """Standardwerte der Ablaufgrenzen (``limits.flow``); ein Paket
    ohne eigene Grenzen liefert ``{}``."""

    flow_limits_schema: Mapping[str, object]
    """JSON Schema der Ablaufgrenzen; ohne eigene Grenzen
    :data:`~ki_dev.runner.limits.EMPTY_FLOW_SCHEMA`."""

    @property
    def output_schemas(self) -> Mapping[str, Mapping[str, object]]:
        """CLI-Antwortschema je JSON-Übergabe; dieselbe Quelle wie
        die Prüfung in ``read``. Fehlende Einträge sind Ladefehler.
        """
        ...

    def catalog(self, call: Call) -> Mapping[str, OperationSpec]:
        """Katalogoperationen, die der Ablauf binden kann."""
        ...

    def read(
        self, call: Call, handoff: Handoff, raw: str
    ) -> tuple[dict, str]:
        """Antwort auf die Übergabe in ``handoff.state`` prüfen und
        deuten: neue Laufdaten und Ereignis; ein Vertragsfehler ist
        :class:`AnswerError`."""
        ...

    def subject(
        self,
        base: TurnInput,
        data: Mapping[str, object],
        path: Sequence[Transition],
    ) -> TurnInput:
        """Eingaben der Übergabe aus den Laufdaten und dem Weg dieses
        Aufrufs ergänzen."""
        ...

    def review(self, state: str) -> bool:
        """Ob die Übergabe in ``state`` prüft (Leitlinien mit ihrem
        Review-Teil)."""
        ...


def load_package_ops(flow: Flow) -> PackageOps:
    """Ops und Antwortschemata des Pakets für den Ausführer laden."""
    ops = _load_package_ops(flow)
    functions = ops.functions if isinstance(ops, FunctionOps) else {}
    for name, binding in flow.bindings.items():
        if binding.params is not None and name not in functions:
            raise FlowError(
                f"{flow.name}.toml: op.{name}.params: "
                "nur für Bindungen von Paketfunktionen zulässig"
            )
    if not isinstance(ops, FunctionOps):
        for state in flow.states.values():
            if state.answer_schema is not None:
                raise FlowError(
                    f"{flow.name}.toml: state.{state.id}.answer_schema:"
                    " nur mit Standard-Paketvertrag zulässig"
                )
    _check_output_schemas(flow, ops)
    return ops


def _load_package_ops(flow: Flow) -> PackageOps:
    if flow.ops is None:
        raise FlowError(f"{flow.name}.toml: kein ops-Modul deklariert")
    module = import_ops(flow)
    if not hasattr(module, "package_ops"):
        return _default_ops(flow, module)
    if not callable(module.package_ops):
        # Auch ``package_ops = None`` ist ein vorhandener, ungültiger
        # Wert, kein fehlendes package_ops.
        raise FlowError(
            f"{flow.name}.toml: ops-Modul {flow.ops} "
            f"({module_location(module)}): package_ops ist nicht "
            "aufrufbar"
        )
    return module.package_ops(flow)


def _check_output_schemas(flow: Flow, ops: PackageOps) -> None:
    try:
        schemas = getattr(ops, "output_schemas", {})
    except ValueError as exc:
        raise FlowError(
            f"{flow.name}.toml: Antwortschemata: {exc}"
        ) from exc
    if not isinstance(schemas, Mapping):
        raise FlowError(f"{flow.name}.toml: Antwortschemata fehlen")
    for state in flow.states.values():
        if not any(
            op.turn is not None and op.do not in flow.bindings
            for op in state.operations
        ):
            continue
        where = f"{flow.name}.toml: {state.id}: Antwortschema"
        schema = schemas.get(state.id)
        if not isinstance(schema, Mapping) or not schema:
            raise FlowError(f"{where} fehlt")
        try:
            StrictValidator.check_schema(schema)
        except SchemaError as exc:
            raise FlowError(f"{where} ungültig") from exc
        if role_of(flow, state.id) is not None:
            check_patterns(schema, where)
    _check_question_schemas(flow, schemas)
    check_answer_field(flow, schemas)


def _check_question_schemas(
    flow: Flow, schemas: Mapping[str, object]
) -> None:
    """Eine Auswahl an Prüffragen (``questions``) steht nur an einem
    Zustand, dessen Antwort genau diese Fragen verlangt."""
    for state in flow.states.values():
        for op in state.operations:
            if op.questions is not None and not _answers_questions(
                schemas.get(state.id), op.questions
            ):
                raise FlowError(
                    f"{flow.name}.toml: {op.turn_key or state.id}: "
                    "questions: Antwort beantwortet keine Prüffragen"
                )


def _answers_questions(
    schema: object, questions: tuple[str, ...]
) -> bool:
    if not isinstance(schema, Mapping):
        return False
    answers = dict(schema.get("properties", {})).get("answers")
    return (
        "answers" in schema.get("required", ())
        and isinstance(answers, Mapping)
        and set(answers.get("required", ())) == set(questions)
    )


def _default_ops(flow: Flow, module: ModuleType) -> PackageOps:
    """Standard-Paketvertrag für ein Modul nur mit Funktionen."""
    functions = package_functions(
        flow, module, pattern=flow.pattern_ops is not None
    )
    halts = question_halts(flow)
    if flow.pattern_ops is None:
        return FunctionOps(EventOps(flow), functions, halts=halts)
    pattern = replace(flow, ops=flow.pattern_ops, pattern_ops=None)
    return FunctionOps(_load_package_ops(pattern), functions, {
        state.id: _event_schema(flow, state)
        for state in flow.states.values()
        if state.answer_schema is not None
    }, halts)


def _event_schema(flow: Flow, state: State) -> dict:
    fields = state.answer_schema or {}
    required = dict.fromkeys([EVENT, *fields.get("required", [])])
    return {
        **fields,
        "type": "object",
        "required": list(required),
        "additionalProperties": False,
        "properties": {
            EVENT: {"enum": sorted({
                edge.event for edge in flow.outgoing(state.id)
            })},
            **fields.get("properties", {}),
        },
    }


def _read_event(
    raw: str, state: str, schema: dict, *, detailed: bool = False,
) -> tuple[dict, str]:
    where = f"Antwort in {state}"
    try:
        answer = json.loads(raw)
    except ValueError as exc:
        raise AnswerError(f"{where}: kein JSON") from exc
    if detailed:
        try:
            validate(answer, schema, where, property_paths=True)
        except BindingError as exc:
            raise AnswerError(str(exc)) from exc
    elif not StrictValidator(schema).is_valid(answer):
        raise AnswerError(f"{where}: verletzt das Antwortschema")
    event = answer.pop(EVENT)
    return answer, event


@dataclass(frozen=True)
class EventOps:
    """Standardteile ohne Muster: Laufmodell, leere Ablaufgrenzen und
    als Antwort ein JSON-Objekt mit einem Ereignis, das aus dem
    Zustand hinausführt."""

    flow: Flow
    model: type[RunModel] = RunModel
    flow_limits: Mapping[str, object] = field(default_factory=dict)
    flow_limits_schema: Mapping[str, object] = field(
        default_factory=lambda: EMPTY_FLOW_SCHEMA
    )

    @property
    def output_schemas(self) -> Mapping[str, dict]:
        return {
            state.id: _event_schema(self.flow, state)
            for state in self.flow.states.values()
            if any(op.turn is not None for op in state.operations)
        }

    def catalog(self, _call: Call) -> Mapping[str, OperationSpec]:
        return {}

    def read(
        self, _call: Call, handoff: Handoff, raw: str
    ) -> tuple[dict, str]:
        state = self.flow.state(handoff.state)
        return _read_event(
            raw, state.id, _event_schema(self.flow, state),
            detailed=state.answer_schema is not None,
        )

    def subject(
        self,
        base: TurnInput,
        _data: Mapping[str, object],
        _path: Sequence[Transition],
    ) -> TurnInput:
        return base

    def review(self, _state: str) -> bool:
        return False


@dataclass(frozen=True)
class FunctionOps:
    """Ops der Basis, ergänzt um Paketfunktionen je Bindung."""

    base: PackageOps
    functions: Mapping[str, PackageFunction]
    answer_schemas: Mapping[str, dict] = field(default_factory=dict)
    halts: frozenset[str] = frozenset()
    """Zustände mit ``halt_questions``; sie nehmen ``answers`` an."""

    @property
    def model(self) -> type[RunModel]:
        return self.base.model

    @property
    def flow_limits(self) -> Mapping[str, object]:
        return self.base.flow_limits

    @property
    def flow_limits_schema(self) -> Mapping[str, object]:
        return self.base.flow_limits_schema

    @property
    def output_schemas(self) -> Mapping[str, Mapping[str, object]]:
        return with_answers(self._declared_schemas, self.halts)

    @property
    def _declared_schemas(self) -> dict[str, Mapping[str, object]]:
        return {**self.base.output_schemas, **self.answer_schemas}

    def catalog(self, call: Call) -> Mapping[str, OperationSpec]:
        return self.base.catalog(call)

    def binding_specs(
        self, overrides: Mapping[str, Mapping[str, ParamValue]]
    ) -> dict[str, OperationSpec]:
        workdir = Path.cwd()
        return {
            name: function.spec(workdir, overrides.get(name, {}))
            for name, function in self.functions.items()
        }

    def read(
        self, call: Call, handoff: Handoff, raw: str
    ) -> tuple[dict, str]:
        state = handoff.state
        if state not in self.halts:
            return self._read(call, handoff, raw)
        try:
            schema = self._declared_schemas[state]
            rest, answers = split_answers(raw, state, schema)
        except BindingError as exc:
            raise AnswerError(str(exc)) from exc
        update, event = self._read(call, handoff, rest)
        return {ANSWERS: answers, **update}, event

    def _read(
        self, call: Call, handoff: Handoff, raw: str
    ) -> tuple[dict, str]:
        if handoff.state in self.answer_schemas:
            return _read_event(
                raw, handoff.state, self.answer_schemas[handoff.state],
                detailed=True,
            )
        return self.base.read(call, handoff, raw)

    def subject(
        self,
        base: TurnInput,
        data: Mapping[str, object],
        path: Sequence[Transition],
    ) -> TurnInput:
        return self.base.subject(base, data, path)

    def review(self, state: str) -> bool:
        return self.base.review(state)
