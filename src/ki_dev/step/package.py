"""Schnittstelle step ↔ Paket: was ein Ablauf für
``ki-dev -f ABLAUF step`` liefert.

Der Aufruf nennt den Zustand und die Antworten. Vorlaufpakete können
die Laufbasis als Artefakt zwischen manuellen Aufrufen bewahren.
step fährt den Ablauf ab diesem Zustand, führt jede Rolle über den
Boten (Executor manual) aus und gibt die nächste Übergabe aus. Was eine
Antwort bedeutet, welche Katalogoperationen der Ablauf eingesteckt
bekommt und welche Eingaben eine Übergabe außer Bead und Leitlinien
braucht, liefern die Ops des Pakets: das Modul ``ops`` des Ablaufs mit
``package_ops(flow)`` (bei Mustern aus dem Katalog). Fehlt
``package_ops``, gilt der Standard-Paketvertrag: die Ops des
Musterkatalogs oder :class:`EventOps`, dazu die Funktionen des Moduls
(:mod:`ki_dev.step.package_functions`).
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

from ki_dev.flow.binding import OperationSpec
from ki_dev.flow.model import Flow, FlowError, Transition
from ki_dev.flow.package import import_ops
from ki_dev.ops.checks.preflight import CommandSpec
from ki_dev.ops.checks.preflight_config import CommandRunner
from ki_dev.ops.checks.recheck import Recheck
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.blocks import TurnInput
from ki_dev.ops.git.finalizer import Finalizer
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.limits import EMPTY_FLOW_SCHEMA
from ki_dev.runner.protocol import RunModel
from ki_dev.step.options import NO_PREFLIGHT_OPTIONS, PreflightRequest
from ki_dev.step.package_functions import (
    EVENT,
    PackageFunction,
    module_location,
    package_functions,
)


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
    """Ops eines Pakets für step."""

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
    """Ops des Pakets für step; ein Ablauf ohne sie läuft nicht über
    step."""
    if flow.ops is None:
        raise FlowError(f"{flow.name}.toml: kein ops-Modul für step")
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
        base = load_package_ops(pattern)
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
    """Ops der Basis, deren Katalog um die Funktionen des Moduls
    ergänzt ist; der Arbeitsordner gilt ab dem Aufbau des Katalogs."""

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
        workdir = Path.cwd()
        return {
            **self.base.catalog(call),
            **{
                name: function.spec(workdir)
                for name, function in self.functions.items()
            },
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
