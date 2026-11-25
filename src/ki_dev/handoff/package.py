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

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from ki_dev.flow.binding import OperationSpec, ParamValue
from ki_dev.flow.model import Flow, FlowError, Transition
from ki_dev.flow.package import import_ops
from ki_dev.handoff.options import (
    NO_PREFLIGHT_OPTIONS,
    PreflightRequest,
)
from ki_dev.handoff.package_functions import (
    EVENT,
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
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.limits import EMPTY_FLOW_SCHEMA
from ki_dev.runner.protocol import RunModel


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
    return ops


def _load_package_ops(flow: Flow) -> PackageOps:
    if flow.ops is None:
        raise FlowError(f"{flow.name}.toml: kein ops-Modul deklariert")
    module = import_ops(flow)
    if not hasattr(module, "package_ops"):
        ops = _default_ops(flow, module)
    elif callable(module.package_ops):
        ops = module.package_ops(flow)
    else:
        # Auch ``package_ops = None`` ist ein vorhandener, ungültiger
        # Wert, kein fehlendes package_ops.
        raise FlowError(
            f"{flow.name}.toml: ops-Modul {flow.ops} "
            f"({module_location(module)}): package_ops ist nicht "
            "aufrufbar"
        )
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
        schema = schemas.get(state.id)
        if not isinstance(schema, Mapping) or not schema:
            raise FlowError(
                f"{flow.name}.toml: {state.id}: Antwortschema fehlt"
            )
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            raise FlowError(
                f"{flow.name}.toml: {state.id}: "
                "Antwortschema ungültig"
            ) from exc
    return ops


def _default_ops(flow: Flow, module: ModuleType) -> PackageOps:
    """Standard-Paketvertrag für ein Modul nur mit Funktionen."""
    base: PackageOps = EventOps(flow)
    if flow.pattern_ops is not None:
        pattern = replace(flow, ops=flow.pattern_ops, pattern_ops=None)
        base = _load_package_ops(pattern)
    functions = package_functions(
        flow, module, pattern=flow.pattern_ops is not None
    )
    return FunctionOps(base, functions)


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
    def output_schemas(self) -> Mapping[str, Mapping[str, object]]:
        return {
            state.id: {
                "type": "object",
                "required": [EVENT],
                "additionalProperties": False,
                "properties": {EVENT: {"enum": sorted({
                    t.event for t in self.flow.outgoing(state.id)
                })}},
            }
            for state in self.flow.states.values()
            if any(op.turn is not None for op in state.operations)
        }

    def catalog(self, _call: Call) -> Mapping[str, OperationSpec]:
        return {}

    def read(
        self, _call: Call, handoff: Handoff, raw: str
    ) -> tuple[dict, str]:
        try:
            answer = json.loads(raw)
        except ValueError as exc:
            raise AnswerError(
                f"Antwort in {handoff.state}: kein JSON"
            ) from exc
        schema = self.output_schemas[handoff.state]
        if not Draft202012Validator(schema).is_valid(answer):
            raise AnswerError(
                f"Antwort in {handoff.state}: verletzt das "
                "Antwortschema"
            )
        return {}, answer[EVENT]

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
        return self.base.output_schemas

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
