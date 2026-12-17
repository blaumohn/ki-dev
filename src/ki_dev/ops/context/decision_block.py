"""Kontextbaustein ``halt_decision``: die Entscheidung des Menschen
am Halt für das nächste Review.

Anders als ``human_decision`` (an den Kanten ``correct``, ohne Text
ein Fehler) gibt der Baustein ohne Entscheidung nichts aus: Ein
Review ohne vorausgehende Entscheidung ist der Regelfall.
"""

from __future__ import annotations

from ki_dev.flow.templates import render
from ki_dev.ops.context.contract import TEXTS
from ki_dev.ops.context.feedback_fields import quoted_lines
from ki_dev.ops.context.turn_input import MissingTurnData, TurnInput


def halt_decision(turn: TurnInput) -> list[str]:
    """Entscheidungstext unter einer Kopfzeile mit dem Halt; ohne
    Entscheidung leer. Text ohne Halt ist ein Fehler, damit das Review
    nie eine Entscheidung ohne Herkunft liest."""
    if turn.decision_text is None:
        return []
    if turn.decision_state is None:
        raise MissingTurnData("decision_state")
    return [
        "",
        render(TEXTS, "halt-decision", state=turn.decision_state),
        *quoted_lines(turn.decision_text),
    ]
