"""Kante einer Antwort und ihre Wirkung, aus dem Ablauf.

Die Antwortprüfung von ``resume``, die Folgeschritte einer Übergabe
und die Halt-Notiz wählen hier dieselbe Kante: die erste Kante des
Ereignisses in Ablaufreihenfolge, deren Wächter alle gelten. Was sie
bewirkt, steht nur im ``hint`` des Ablaufs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ki_dev.flow.contract import Flow, Transition

NO_HINT = "(kein Hinweis im Ablauf)"
"""Wirkung einer gewählten Kante ohne ``hint``: Pakete außerhalb des
Gerüsts erzwingen ihn nicht, ein Halt darf daran nicht scheitern."""


@dataclass(frozen=True)
class AnswerChoice:
    """Gewählte Kante oder, wenn keine gilt, die nicht erfüllten
    Wächter (sortiert, wie im Ablauf mit ``!``) der geprüften Kanten
    und ob das Ereignis Eskalationskanten hat."""

    transition: Transition | None
    shown: Transition | None = None
    """Kante, deren Ziel die Anzeige nennt: die gewählte; ohne
    geltende Kante die Eskalationskante (die erste, deren Wächter
    gelten, sonst die erste), ohne Eskalationskante die erste
    geprüfte."""
    unmet: tuple[str, ...] = ()
    escalates: bool = False


def choose_answer(
    flow: Flow,
    state: str,
    event: str,
    holds: Callable[[str], bool],
    *,
    escalations: bool,
) -> AnswerChoice:
    """Kante, die ``event`` in ``state`` nähme; ``holds`` wertet einen
    Wächternamen ohne ``!`` aus. Mit ``escalations=False`` zählen nur
    Kanten ohne Eskalation."""
    candidates = flow.candidates(state, event)
    checked = [
        t for t in candidates if escalations or t.escalation is None
    ]
    unmet: set[str] = set()
    for transition in checked:
        failed = _failed(transition, holds)
        if not failed:
            return AnswerChoice(transition, transition)
        unmet.update(failed)
    escalated = [t for t in candidates if t.escalation is not None]
    fallback = (escalated or checked or [None])[0]
    shown = next(
        (t for t in escalated if not _failed(t, holds)), fallback,
    )
    return AnswerChoice(
        None, shown, tuple(sorted(unmet)), bool(escalated),
    )


def _failed(
    transition: Transition, holds: Callable[[str], bool]
) -> list[str]:
    """Wächter der Kante, die nicht gelten (``!NAME`` verneint)."""
    return [
        name for name in transition.cond
        if holds(name.removeprefix("!")) == name.startswith("!")
    ]


def answer_effect(choice: AnswerChoice, bead: str | None) -> str:
    """Kurzbedeutung der Antwort: ``hint`` der gewählten Kante mit
    eingesetzter Bead-ID, sonst Eskalation oder Abweisung mit den
    Wächternamen. Ohne Bead-ID ist ``{bead}`` im Hinweis ein Fehler."""
    if choice.transition is not None:
        hint = choice.transition.hint
        if hint is None:
            return NO_HINT
        if bead is None and "{bead}" in hint:
            edge = choice.transition
            raise ValueError(
                f"{edge.source} --{edge.event}-->: Hinweis nennt "
                "{bead}, der Lauf kennt keinen Bead"
            )
        return hint.replace("{bead}", bead or "")
    outcome = "Eskalation" if choice.escalates else "abgewiesen"
    return f"{outcome}, Wächter gilt nicht: {', '.join(choice.unmet)}"
