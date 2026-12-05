"""Felder einer Übergabe, die von der vorliegenden Rückmeldung
abhängen."""

from __future__ import annotations

from ki_dev.flow.templates import text
from ki_dev.ops.context.contract import TEXTS
from ki_dev.ops.context.turn_input import TurnInput


def rejection_rule(turn: TurnInput) -> str:
    """Regel zu abgelehnten Feldern auf eigener Zeile; ohne
    Rückmeldung leer."""
    if turn.feedback is None:
        return ""
    return f"\n{text(TEXTS, 'rejection-rule')}"
