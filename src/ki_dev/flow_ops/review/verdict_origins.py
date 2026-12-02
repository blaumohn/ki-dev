"""Prüfung des Urteilswegs: wer ``verdict`` schreibt und wer es liest.

Jeder Zustand der Art review schreibt unter demselben Schlüssel
``verdict``; das zuletzt gefällte Urteil gilt. Damit Korrektur und
Entscheidung das Urteil des richtigen Reviews lesen, nennt ihre
Eingabe ``verdict`` alle Review-Zustände als Herkunft, die zu ihnen
führen.
"""

from __future__ import annotations

from ki_dev.flow.contract import FlowError
from ki_dev.flow.origins import origin_names
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import REVIEW_KIND, VERDICT


def check_verdict_origins(flow: ReviewFlow) -> None:
    """Herkunft von ``verdict`` stimmt mit den Review-Zuständen
    überein; sonst ``FlowError`` mit Feldpfad."""
    declared = _declared_origins(flow)
    for state, origins in declared.items():
        _require_reviews(flow, state, origins)
    for transition in flow.flow.transitions:
        target = declared.get(transition.target)
        if (
            target is not None
            and flow.flow.state(transition.source).kind == REVIEW_KIND
            and transition.source not in target
        ):
            raise _error(
                flow, transition.target,
                f"{transition.source} fehlt als Herkunft",
            )


def _declared_origins(flow: ReviewFlow) -> dict[str, tuple[str, ...]]:
    """Zustand → Herkünfte seiner Eingabe ``verdict``."""
    return {
        state.id: origin_names(origin)
        for state in flow.flow.states.values()
        for operation in state.operations
        for name, origin in operation.inputs
        if name == VERDICT
    }


def _require_reviews(
    flow: ReviewFlow, state: str, origins: tuple[str, ...]
) -> None:
    for origin in origins:
        if flow.flow.state(origin).kind != REVIEW_KIND:
            raise _error(
                flow, state,
                f"{origin} ist kein Zustand der Art {REVIEW_KIND}",
            )


def _error(flow: ReviewFlow, state: str, cause: str) -> FlowError:
    return FlowError(
        f"{flow.file}: state.{state}.input.{VERDICT}: {cause}"
    )
