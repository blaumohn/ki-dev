"""Schnittstelle step ↔ Paket: was ein Ablauf für
``ki-dev -f ABLAUF step`` liefert.

Der Aufruf nennt den Zustand und die Antworten. Vorlaufpakete können
die Laufbasis als Artefakt zwischen manuellen Aufrufen bewahren.
step fährt den Ablauf ab diesem Zustand, führt jede Rolle über den
Boten (Executor manual) aus und gibt die nächste Übergabe aus. Was eine
Antwort bedeutet, welche Katalogoperationen der Ablauf eingesteckt
bekommt und welche Eingaben eine Übergabe außer Bead und Leitlinien
braucht, liefern die Ops des Pakets: das Modul ``ops`` des Ablaufs mit
``package_ops(flow)`` (bei Mustern aus dem Katalog).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from ki_dev.flow.binding import OperationSpec
from ki_dev.flow.model import Flow, FlowError, Transition
from ki_dev.flow.package import import_ops
from ki_dev.ops.checks.preflight import CommandSpec
from ki_dev.ops.checks.preflight_config import CommandRunner
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.blocks import TurnInput
from ki_dev.ops.git.finalizer import Finalizer
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.protocol import RunModel
from ki_dev.step.options import NO_PREFLIGHT_OPTIONS, PreflightRequest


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
    factory = getattr(module, "package_ops", None)
    if not callable(factory):
        # Der Ort des geladenen Moduls: ``./PAKET`` sagt nicht, welches
        # Paket gemeint ist, wenn mehrere Orte es anbieten.
        raise FlowError(
            f"{flow.name}.toml: ops-Modul {flow.ops} "
            f"({getattr(module, '__file__', None) or module.__name__}) "
            "ohne package_ops(flow)"
        )
    ops = factory(flow)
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
