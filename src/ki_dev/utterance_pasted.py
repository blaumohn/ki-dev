"""Eingefügte Absätze in einer Nachricht des Menschen erkennen.

Fremd ist ein Absatz, wenn er in einem Code-Zaun steht, alle seine
Zeilen mit ``>``, ``│``, ``⏺`` oder ``$`` beginnen oder er als Ganzes
ein Zitat in „…“ über 80 Zeichen ist. An seiner Stelle steht
:data:`MARKER`. Hüllen ``<pasted_content …>`` sind kein Fremdmerkmal:
Der Mensch fügt auch eigene Texte so ein; nur die Hülle entfällt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MARKER = "[…]"
QUOTE_MIN_CHARS = 81
_LINE_PREFIXES = (">", "│", "⏺", "$")
_FENCES = ("```", "~~~")
_WRAPPER = re.compile(r"</?pasted_content\b[^>]*>")


@dataclass(frozen=True)
class Split:
    """Eigener Text mit Platzhaltern und die ausgesonderten Absätze."""

    text: str
    pasted: tuple[str, ...]


def unwrap(text: str) -> str:
    """Hüllen ``<pasted_content …>`` entfernen, Inhalt behalten."""
    return _WRAPPER.sub("", text)


def split_pasted(text: str) -> Split:
    """Fremde Absätze durch :data:`MARKER` ersetzen; Zeilen und
    Leerzeilen des eigenen Texts bleiben unverändert."""
    kept: list[str] = []
    pasted: list[str] = []
    for block in _blocks(text.split("\n")):
        if _is_pasted(block):
            pasted.append("\n".join(block))
            kept.append(MARKER)
        else:
            kept += block
    return Split("\n".join(kept), tuple(pasted))


def _blocks(lines: list[str]) -> list[list[str]]:
    """Absätze und Zäune; jede Leerzeile außerhalb eines Zauns ist ein
    eigener Block, damit sie unverändert erhalten bleibt."""
    blocks: list[list[str]] = []
    index = 0
    while index < len(lines):
        end = (
            _paragraph_end(lines, index)
            if lines[index].strip()
            else index + 1
        )
        blocks.append(lines[index:end])
        index = end
    return blocks


def _paragraph_end(lines: list[str], start: int) -> int:
    if _is_fence(lines[start]):
        return _fence_end(lines, start)
    index = start
    while (
        index < len(lines)
        and lines[index].strip()
        and not _is_fence(lines[index])
    ):
        index += 1
    return index


def _fence_end(lines: list[str], start: int) -> int:
    """Ende nach der schließenden Zaunzeile; offen bis Textende."""
    for index in range(start + 1, len(lines)):
        if _is_fence(lines[index]):
            return index + 1
    return len(lines)


def _is_fence(line: str) -> bool:
    return line.lstrip().startswith(_FENCES)


def _is_pasted(block: list[str]) -> bool:
    if _is_fence(block[0]):
        return True
    if all(line.lstrip().startswith(_LINE_PREFIXES) for line in block):
        return True
    joined = "\n".join(block).strip()
    return (
        len(joined) >= QUOTE_MIN_CHARS
        and joined.startswith("„")
        and joined.endswith("“")
    )
