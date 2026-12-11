"""Felder einer Übergabe, die von der vorliegenden Rückmeldung
abhängen, und das Zitieren von Nutzertext."""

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


def quoted_lines(value: str) -> list[str]:
    """Nutzertext zeilenweise als Zitat (``| …``)."""
    return [
        f"| {_quoted(line)}".rstrip() for line in value.splitlines()
    ]


def _quoted(line: str) -> str:
    """Zeile der Rückmeldung ohne Steuerzeichen (auch ANSI-Escapes);
    Leerraum bleibt Zeichen für Zeichen erhalten, es wird nur an den
    Enden gekürzt: Nutzertext bleibt erkennbar."""
    return "".join(
        " " if ch.isspace() else ch
        for ch in line
        if ch.isprintable() or ch.isspace()
    ).strip()
