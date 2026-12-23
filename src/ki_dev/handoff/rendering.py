"""Darstellung der deklarierten Übergaben eines Schritts."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import PurePath

from ki_dev.flow.model import Flow, Operation, Transition, Turn
from ki_dev.flow.origins import Origin, origin_names, origin_text
from ki_dev.handoff.package import PackageOps
from ki_dev.handoff.renewal import renewed_text
from ki_dev.handoff.turn import hand_over, require_valid
from ki_dev.handoff_limit import BaseLimit
from ki_dev.ops.checks.preflight_config import (
    CONFIG_FILE,
    CONFIG_TABLE,
    CommandSpec,
    PreflightConfigError,
    PreflightConfigMissing,
)
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.checks import CheckList
from ki_dev.ops.context.guidelines import GuidelineSection
from ki_dev.ops.context.named_files import named_file_thresholds
from ki_dev.ops.context.source_refs import ResolveSources
from ki_dev.ops.context.turn_input import MissingTurnData, TurnInput
from ki_dev.runner.start_checks import CheckSource

Guidelines = Callable[[Turn, BeadInput], Sequence[GuidelineSection]]
"""Leitlinien des gerenderten Turns (Zustand oder Kante) für den
gelesenen Vorgang."""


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
    einem Schreibzug zeigt; ein Lesefehler bleibt sichtbar.
    ``resolve_sources`` löst die Quellenverweise für eine Übergabe mit
    dem Baustein ``source_refs`` auf. ``flow_limits`` sind die
    aufgelösten Ablaufgrenzen des Laufs (:meth:`use_flow_limits`);
    ohne Lauf leer."""

    read_issue: Callable[[], BeadInput]
    flow: Flow
    ops: PackageOps
    guidelines: Guidelines
    resolve_sources: ResolveSources = field(kw_only=True)
    limit: BaseLimit | None = None
    subject: TurnInput | None = None
    criteria_checks: Sequence[CommandSpec] | None = None
    missing_recheck: bool = False
    check_source: CheckSource | None = None
    checks: CheckList | PreflightConfigError | None = None
    flow_limits: Mapping[str, object] = field(default_factory=dict)

    def use_flow_limits(
        self, flow_limits: Mapping[str, object]
    ) -> None:
        """Ablaufgrenzen des Laufs für die Übergaben übernehmen; eine
        halbe oder widersprüchliche Angabe der Schwellen des
        Größenmaßes ist ein Fehler."""
        named_file_thresholds(flow_limits)
        self.flow_limits = dict(flow_limits)

    def text(
        self,
        state: str,
        data: Mapping[str, object],
        path: Sequence[Transition],
        attempt: str | None = None,
        *,
        guards: frozenset[str],
        relay: bool,
        subagents_locked: bool,
        transcripts: PurePath,
        renewed: bool = False,
    ) -> str | None:
        """Übergabe in ``state`` nach dem Weg ``path``; ``None``, wenn
        der Ablauf dort keine bestimmt (Ende ohne Nachricht).
        ``guards`` sind die am Laufmodell geltenden Wächter, ``relay``
        ist wahr, wenn ein Bote (Adapter manual) die Übergabe
        überbringt, ``subagents_locked``, wenn der Executor
        Unter-Agenten technisch sperrt, ``transcripts`` der
        Transkriptordner des Empfängers, ``renewed``, wenn die Sitzung
        nach einer Pause neu ist (:mod:`ki_dev.handoff.renewal`)."""
        declared = _declared_turn(self.flow, state, path)
        if declared is None:
            return None
        turn, inputs = declared
        missing_input(
            f"Übergabe in {state}", inputs, data,
            role_answered(self.flow),
        )
        checks = turn_checks(turn.context, self.checks)
        issue = self.read_issue()
        if handoff_operation(self.flow, state) is not None:
            require_valid(
                issue, self.flow, state, self.criteria_checks,
                self.missing_recheck, self.check_source,
            )
            self.criteria_checks = None  # nur die erste Übergabe
            self.missing_recheck = False
        base = partial(
            TurnInput, issue, self.flow, relay=relay,
            subagents_locked=subagents_locked, attempt=attempt,
            data=dict(data), guards=guards,
            flow_limits=self.flow_limits,
        )
        self.subject = self._subject(
            base(state, checks=checks), turn, data,
            path if relay else (), transcripts,
        )
        rendered = self._hand_over(state, turn, self.subject)
        if not renewed:
            return rendered

        def assignment(target: str, operation: Operation) -> str:
            assigned = operation.turn
            assert assigned is not None
            missing_input(
                f"Übergabe in {target}", operation.inputs, data,
                role_answered(self.flow),
            )
            checks = turn_checks(assigned.context, self.checks)
            subject = self._subject(
                base(target, checks=checks), assigned, data, (),
                transcripts,
            )
            return self._hand_over(target, assigned, subject)

        return renewed_text(
            self.flow, _assigned_operations(self.flow, state), turn,
            rendered, self.subject, assignment,
        )

    def _subject(
        self,
        base: TurnInput,
        turn: Turn,
        data: Mapping[str, object],
        path: Sequence[Transition],
        transcripts: PurePath,
    ) -> TurnInput:
        """Eingaben der Übergabe ``turn`` samt ihren Leitlinien und
        den Quellen unter dem Transkriptordner ``transcripts``."""
        if "source_refs" in turn.context:
            base = replace(
                base,
                sources=self.resolve_sources(base.issue, transcripts),
            )
        if "guidelines" in turn.context:
            base = replace(
                base, guidelines=self.guidelines(turn, base.issue)
            )
        return self.ops.subject(base, data, path)

    def _hand_over(
        self, state: str, turn: Turn, subject: TurnInput
    ) -> str:
        try:
            return hand_over(self.flow, turn, subject, self.limit)
        except MissingTurnData as exc:
            raise InputMissingError(
                f"Übergabe in {state}", exc.name, None
            ) from exc


def _assigned_operations(
    flow: Flow, state: str
) -> tuple[tuple[str, Operation], tuple[str, Operation]]:
    """Operation der Runde und die, die den Auftrag der Rolle trägt."""
    own = handoff_operation(flow, state)
    assert own is not None
    if own.assignment is None:
        return (state, own), (state, own)
    assigned = handoff_operation(flow, own.assignment)
    assert assigned is not None
    return (state, own), (own.assignment, assigned)


def turn_checks(
    context: Collection[str],
    value: CheckList | PreflightConfigError | None,
) -> CheckList | None:
    """Prüfliste der Übergabe mit diesem Kontext. Der Baustein
    ``checks`` braucht eine gültige Konfiguration; nur
    ``criteria_commands`` zeigt bei fehlender Projekttabelle eine
    leere Liste, wie der Start eines Ablaufs mit Vorlauf (kein Befehl
    hat dann einen Eintrag). Eine ungültige Konfiguration bleibt ein
    Fehler."""
    if "checks" in context:
        if isinstance(value, PreflightConfigError):
            raise value
        return value
    if "criteria_commands" not in context:
        return None
    if isinstance(value, PreflightConfigMissing):
        return CheckList(
            f"[{CONFIG_TABLE}.checks] in {CONFIG_FILE} (fehlt)", ()
        )
    if isinstance(value, PreflightConfigError):
        raise value
    return value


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
    inputs: Sequence[tuple[str, Origin]],
    data: Mapping[str, object],
    is_turn: Callable[[str], bool] = lambda _state: False,
) -> None:
    """Deklarierte Eingaben müssen in den Laufdaten stehen; bei
    mehreren Herkünften nennt die Diagnose alle. Eine Antwort einer
    Rolle (``is_turn`` für den Herkunftszustand) mit ``None`` gilt als
    nicht geliefert; das Ergebnis einer Operation mit ``None`` ist
    geliefert."""
    for name, origin in inputs:
        if isinstance(origin, dict) and origin["optional"]:
            continue
        if name not in data or (
            data[name] is None
            and any(is_turn(state) for state in origin_names(origin))
        ):
            raise InputMissingError(where, name, origin_text(origin))


def role_answered(flow: Flow) -> Callable[[str], bool]:
    """Ob ein Zustand eine Übergabe an eine Rolle ist."""
    return lambda state: handoff_operation(flow, state) is not None


def _declared_turn(
    flow: Flow, state: str, path: Sequence[Transition]
) -> tuple[Turn, Sequence[tuple[str, Origin]]] | None:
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
