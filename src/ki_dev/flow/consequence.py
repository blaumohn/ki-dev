"""Folgen eines Ergebnisses: Prüfer ohne Wirkung, Fragen an Menschen.

Ein Prüfer (Rolle mit ``purpose = "review"``) hat eine Folge, wenn
sein Ergebnis entscheidet, ob eine andere Rolle oder ein Mensch an die
Reihe kommt. Ein Ziel, das jeder Ausgang erreicht, hängt nicht vom
Ergebnis ab; die Rückkehr zum Prüfer oder zur Auswertung zählt nicht.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ki_dev.flow.contract import FINAL_KIND, WAIT_KIND, Flow, State
from ki_dev.flow.validation import targets

REVIEW = "review"


@dataclass(frozen=True)
class ReviewWithoutConsequence:
    role: str
    state: str
    evaluators: tuple[str, ...]
    """Zustände, die das Ergebnis auswerten; leer: keiner."""


@dataclass(frozen=True)
class HumanQuestion:
    role: str
    state: str
    targets: tuple[str, ...]


def reviews_without_consequence(
    flow: Flow,
) -> tuple[ReviewWithoutConsequence, ...]:
    """Prüfer, deren Ergebnis nichts auslöst, in der Reihenfolge der
    Zustände; Rollen mit ``without_consequence`` entfallen."""
    findings = []
    for state in flow.states.values():
        role = _role(state)
        if role is None or not _must_have_consequence(flow, role):
            continue
        evaluators = _evaluators(flow, state)
        if not any(
            _has_consequence(flow, evaluator, state.id)
            for evaluator in evaluators
        ):
            findings.append(
                ReviewWithoutConsequence(role, state.id, evaluators)
            )
    return tuple(findings)


def warning_text(finding: ReviewWithoutConsequence) -> str:
    if finding.evaluators:
        reason = (
            f"Auswertung in {', '.join(finding.evaluators)} löst weder "
            "Korrektur noch eigene Frage an den Menschen aus"
        )
    else:
        reason = "kein Zustand wertet das Ergebnis aus"
    return (
        f"Prüfer ohne Folge: Rolle {finding.role} im Zustand "
        f"{finding.state}: {reason}; abschalten mit Begründung in "
        f"[roles.{finding.role}] without_consequence"
    )


def human_questions(flow: Flow) -> tuple[HumanQuestion, ...]:
    """Je Zustand mit Rolle die Halte beim Menschen, die auf ihn
    folgen können; Zustände ohne solchen Halt entfallen."""
    questions = []
    for state in flow.states.values():
        role = _role(state)
        if role is None:
            continue
        landing = _landing(flow, _successors(flow, state.id))
        humans = tuple(
            other.id
            for other in flow.states.values()
            if other.id in landing and _is_human(flow, other)
        )
        if humans:
            questions.append(HumanQuestion(role, state.id, humans))
    return tuple(questions)


def _must_have_consequence(flow: Flow, role: str) -> bool:
    declared = flow.roles[role]
    return (
        declared.get("purpose") == REVIEW
        and "without_consequence" not in declared
    )


def _evaluators(flow: Flow, reviewer: State) -> tuple[str, ...]:
    """Der Prüfer selbst, wenn er mehr als ein verschiedenes Ereignis
    hat oder sich ein Ereignis nach Wächtern zu Kanten mit
    verschiedenen Zielen verzweigt. Nur sonst gilt je Weg der erste
    automatische Zustand, dessen Bindung ein Antwortfeld liest."""
    if _branches(flow, reviewer.id):
        return (reviewer.id,)
    fields = set((reviewer.answer_schema or {}).get("properties", ()))
    found = set()
    visited = {reviewer.id}
    pending = _successors(flow, reviewer.id)
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        state = flow.state(name)
        if _is_stop(flow, state):
            continue
        if _reads(flow, state, fields):
            found.add(name)
        else:
            pending |= _successors(flow, name)
    return tuple(name for name in flow.states if name in found)


def _branches(flow: Flow, state: str) -> bool:
    edges = flow.outgoing(state)
    events = {edge.event for edge in edges}
    destinations = {frozenset(targets(flow, edge)) for edge in edges}
    return len(events) > 1 or len(destinations) > 1


def _reads(flow: Flow, state: State, fields: set[str]) -> bool:
    return any(
        fields.intersection(flow.bindings[operation.do].input)
        for operation in state.operations
        if operation.do in flow.bindings
    )


def _has_consequence(flow: Flow, evaluator: str, reviewer: str) -> bool:
    """Ein Ausgang der Auswertung erreicht eine Korrektur oder einen
    Menschen, den nicht jeder andere auch erreicht. Verglichen werden
    Kanten, weil sich ein Ereignis nach Wächtern verzweigen kann."""
    origin = {evaluator, reviewer}
    landings = [
        landing
        for edge in flow.outgoing(evaluator)
        if (landing := _landing(flow, targets(flow, edge), origin))
    ]
    if not landings:
        return False
    depending = set.union(*landings) - set.intersection(*landings)
    return any(_is_effect(flow, flow.state(name)) for name in depending)


def _is_effect(flow: Flow, state: State) -> bool:
    role = _role(state)
    return _is_human(flow, state) or (
        role is not None and flow.roles[role].get("purpose") != REVIEW
    )


def _landing(
    flow: Flow, start: Iterable[str], excluded: Iterable[str] = ()
) -> set[str]:
    """Erste Haltepunkte, die von ``start`` aus durch automatische
    Zustände erreichbar sind; Wege über ``excluded`` enden dort."""
    stops = set()
    visited = set(excluded)
    pending = set(start)
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        if _is_stop(flow, flow.state(name)):
            stops.add(name)
        else:
            pending |= _successors(flow, name)
    return stops


def _successors(flow: Flow, state: str) -> set[str]:
    return {
        target
        for edge in flow.outgoing(state)
        for target in targets(flow, edge)
    }


def _is_stop(flow: Flow, state: State) -> bool:
    return (
        _role(state) is not None
        or _is_human(flow, state)
        or state.kind == FINAL_KIND
    )


def _is_human(flow: Flow, state: State) -> bool:
    """Halt der Art ``wait`` oder eine Übergabe ohne Rolle."""
    return state.kind == WAIT_KIND or any(
        operation.role is None and operation.do not in flow.bindings
        for operation in state.operations
    )


def _role(state: State) -> str | None:
    return next(
        (op.role for op in state.operations if op.role is not None),
        None,
    )
