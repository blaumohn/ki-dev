"""Übergabe an eine nach der Pause an der Kontextgrenze neue Sitzung:
Vorspann, Auftrag der Rolle, offener Einwand und die Übergabe der Runde.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from ki_dev.flow.model import Flow, Operation, Turn
from ki_dev.flow.templates import render, text
from ki_dev.ops.context.contract import one_line
from ki_dev.ops.context.turn_input import TurnInput

_TEXTS = "turns"

Assignment = Callable[[str, Operation], str]
"""Übergabetext des Auftrags: Zustand und seine Operation."""


def renewed_text(
    flow: Flow,
    operations: Sequence[tuple[str, Operation]],
    turn: Turn,
    round_text: str,
    subject: TurnInput,
    assignment: Assignment,
) -> str:
    """``operations``: die Übergabe der Runde und die des Auftrags, je
    mit ihrem Zustand; ``turn`` und ``round_text`` sind die der Runde.
    Ist die Runde selbst der Auftrag, steht ihr Text einmal."""
    (state, _), (target, assigned) = operations
    repeated = (target, assigned.turn) == (state, turn)
    parts = [
        text(_TEXTS, "renewed-session"),
        round_text if repeated else assignment(target, assigned),
        _objection(flow, subject),
        "" if repeated else round_text,
    ]
    return "\n\n".join(part.rstrip("\n") for part in parts if part)


def _objection(flow: Flow, subject: TurnInput) -> str:
    """Letztes Urteil, solange es ein Befund ist; sonst leer."""
    verdict = subject.verdict
    if verdict is None or verdict.event not in flow.finding_classes:
        return ""
    return render(
        _TEXTS, "open-objection",
        event=verdict.event,
        judgement=flow.verdict(verdict.event).value,
        ref=verdict.requirement_ref,
        detail=one_line(verdict.detail),
    )
