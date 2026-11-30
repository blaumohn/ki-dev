"""Prozessausgaben bereinigen und sichtbar begrenzen.

Neutrales Modul für Vorlauf und Startschritte des Ausführers; es
importiert nichts aus ki_dev.
"""

from __future__ import annotations

import re

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def clean(text: str) -> str:
    """ANSI-Sequenzen und Steuerzeichen außer Tab und Zeilenumbruch
    entfernen."""
    return _CONTROL_CHARS.sub("", _ANSI_ESCAPE.sub("", text))


def bounded(text: str, limit: int, *, inline: bool = False) -> str:
    """Anfang und Ende behalten, die Auslassung sichtbar markieren.

    ``inline`` hält das Ergebnis einzeilig (für argv im Bericht);
    sonst steht die Markierung auf eigener Zeile (Prozessausgabe).
    """
    if len(text) <= limit:
        return text
    head = limit // 2
    tail = limit - head
    omitted = len(text) - limit
    if inline:
        return f"{text[:head]}…(+{omitted})…{text[-tail:]}"
    return (
        f"{text[:head]}\n[... {omitted} Zeichen ausgelassen ...]\n"
        f"{text[-tail:]}"
    )
