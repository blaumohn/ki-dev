"""Felder einer Übergabe, die vom Empfänger abhängen: Bote (``relay``)
und Sperre für Unter-Agenten (``subagents_locked``)."""

from __future__ import annotations

from ki_dev.flow.templates import text
from ki_dev.ops.context.contract import TEXTS
from ki_dev.ops.context.turn_input import TurnInput


def relay_answer(turn: TurnInput) -> str:
    """Satz an den Boten mit Leerzeichen; ohne ``relay`` leer."""
    if not turn.relay:
        return ""
    return f" {text(TEXTS, 'relay-answer')}"


def no_subagents(turn: TurnInput) -> str:
    """Bitte ohne Unter-Agenten als Zeilenende der Bead-Zeile; wo der
    Executor sie technisch sperrt, leer."""
    if turn.subagents_locked:
        return ""
    return f"\n{text(TEXTS, 'no-subagents')}"


def answer_done(turn: TurnInput) -> str:
    return text(TEXTS, "answer-done") + relay_answer(turn)
