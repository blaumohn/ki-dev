"""Darstellung der deklarierten Übergaben eines Schritts."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from ki_dev.flow.model import Flow, Operation, Transition, Turn
from ki_dev.handoff.package import PackageOps
from ki_dev.handoff.turn import hand_over, require_valid
from ki_dev.ops.checks.preflight_config import (
    CommandSpec,
    PreflightConfigError,
)
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.checks import CheckList
from ki_dev.ops.context.guidelines import GuidelineSection
from ki_dev.ops.context.turn_input import MissingTurnData, TurnInput

Guidelines = Callable[[Turn], Sequence[GuidelineSection]]
"""Leitlinien des gerenderten Turns (Zustand oder Kante)."""


class InputMissingError(ValueError):
    """Eine Übergabe oder Kante braucht Laufdaten, die dieser Aufruf
    nicht mitbringt (Exit 2)."""

    def __init__(self, where: str, name: str, origin: str | None):
        source = (
            f"aus {origin}"
            if origin is not None
            else "Herkunft im Ablauf nicht deklariert"
        )
        super().__init__(f"{where} braucht {name} ({source})")


@dataclass
class Rendering:
    """Übergaben dieses Aufrufs aus ihrer Deklaration; ``subject``
    ist die Eingabe der zuletzt gerenderten. ``read_issue`` liest den
    Vorgang je gerenderter Übergabe neu, damit sie den Stand nach
    einem Schreibzug zeigt; ein Lesefehler bleibt sichtbar."""

    read_issue: Callable[[], BeadInput]
    flow: Flow
    ops: PackageOps
    guidelines: Guidelines
    limit: int | None = None
    subject: TurnInput | None = None
    criteria_checks: Sequence[CommandSpec] | None = None
    missing_recheck: bool = False
    checks: CheckList | PreflightConfigError | None = None

    def text(
        self,
        state: str,
        data: Mapping[str, object],
        path: Sequence[Transition],
        attempt: str | None = None,
        *,
        guards: frozenset[str],
        answered_handoff: bool = True,
    ) -> str | None:
        """Übergabe in ``state`` nach dem Weg ``path``; ``None``, wenn
        der Ablauf dort keine bestimmt (Ende ohne Nachricht).
        ``guards`` sind die am Laufmodell geltenden Wächter."""
        declared = _declared_turn(self.flow, state, path)
        if declared is None:
            return None
        turn, inputs = declared
        missing_input(f"Übergabe in {state}", inputs, data)
        checks = self.checks if "checks" in turn.context else None
        if isinstance(checks, PreflightConfigError):
            raise checks
        issue = self.read_issue()
        if handoff_operation(self.flow, state) is not None:
            require_valid(
                issue, self.flow, state, self.criteria_checks,
                self.missing_recheck,
            )
            self.criteria_checks = None  # nur die erste Übergabe
            self.missing_recheck = False
        base = TurnInput(
            issue,
            self.flow,
            state,
            attempt=attempt,
            guidelines=(
                self.guidelines(turn)
                if "guidelines" in turn.context
                else ()
            ),
            checks=checks,
            data=dict(data),
            guards=guards,
        )
        self.subject = self.ops.subject(
            base, data, path if answered_handoff else ()
        )
        try:
            return hand_over(self.flow, turn, self.subject, self.limit)
        except MissingTurnData as exc:
            raise InputMissingError(
                f"Übergabe in {state}", exc.name, None
            ) from exc


def handoff_operation(flow: Flow, state: str) -> Operation | None:
    """Die Übergabe an einen Executor in ``state`` (``turn``/``ask``:
    Operation mit Vorlage und ohne Bindung) oder ``None``."""
    for operation in flow.state(state).operations:
        if (
            operation.turn is not None
            and operation.do not in flow.bindings
        ):
            return operation
    return None


def missing_input(
    where: str,
    inputs: Sequence[tuple[str, str | dict]],
    data: Mapping[str, object],
) -> None:
    """Deklarierte Eingaben müssen in den Laufdaten stehen."""
    for name, origin in inputs:
        if isinstance(origin, dict):
            if origin["optional"]:
                continue
            origin = origin["from"]
        if name not in data:
            raise InputMissingError(where, name, origin)


def _declared_turn(
    flow: Flow, state: str, path: Sequence[Transition]
) -> tuple[Turn, Sequence[tuple[str, str | dict]]] | None:
    """Die Übergabe laut Ablauf mit ihren Eingaben: die der letzten
    Kante des Weges, die eine bestimmt, sonst die der Operation des
    Zustands."""
    for transition in reversed(path):
        if transition.turn is not None:
            return transition.turn, transition.inputs
    operation = handoff_operation(flow, state)
    if operation is None or operation.turn is None:
        return None
    return operation.turn, operation.inputs
