"""Stufe 1: Marken und Hüllen einer Menschnachricht.

Teilt den Text lückenlos in Bereiche. Ein Bereich ist fest
(``technik``, ``unklar``) oder geht an den Textabgleich (Stufe 2) mit
einem Ersatz für Text ohne Treffer:

- Code-Zaun (```` ``` ```` oder ``~~~``) samt Zaunzeilen: technik.
- Zaun oder Hülle ohne Ende: Rest der Nachricht unklar.
- ``<pasted_content …>…</pasted_content …>`` und
  ``<zitat …>…</zitat …>``: Tags technik, Inhalt ``quote``.
- Absatz aus ``>``-Zeilen, „…“ und "…" ab ``QUOTE_MIN_CHARS``:
  ``quote``.
- Kürzere Anführungen („…“, "…"): ``short``.
- Übriger Text, auch in Backticks: ``plain``.

``quote`` ohne Treffer wird unklar, ``short`` und ``plain`` eigen.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from ki_dev.utterance_pasted import QUOTE_MIN_CHARS

TECHNIK = "technik"
UNKLAR = "unklar"
QUOTE = "quote"
SHORT = "short"
PLAIN = "plain"

_BLOCK = re.compile(
    r"(?P<fence>^[ \t]*(?P<ticks>`{3,}|~{3,})[^\n]*(?:\n|$))"
    r"|(?P<huelle><pasted_content\b[^>]*>)"
    r"|(?P<zitat_tag><zitat\b[^>]*>)"
    r"|(?P<zitat_absatz>^(?:[ \t]*>[^\n]*(?:\n|$))+)",
    re.MULTILINE,
)
_CLOSING_TAGS = {
    "huelle": re.compile(r"</pasted_content\b[^>]*>"),
    "zitat_tag": re.compile(r"</zitat\b[^>]*>"),
}
_INLINE = re.compile(r"`[^`\n]+`|„[^“„]+“|\"[^\"\n]+\"")
_BLANK_BEFORE = re.compile(r"(?:^|\n)[ \t]*\n\Z")
_BLANK_AFTER = re.compile(r"[ \t]*(?:\n|\Z)")


@dataclass(frozen=True)
class Region:
    von: int
    bis: int
    mode: str


@dataclass(frozen=True)
class Marks:
    regions: tuple[Region, ...]
    kinds: Counter


def find_marks(text: str) -> Marks:
    """Bereiche in Textreihenfolge und Zahl der Marken je Art."""
    regions: list[Region] = []
    kinds: Counter = Counter()
    plain_from = 0
    search_from = 0
    while (match := _BLOCK.search(text, search_from)) is not None:
        kind = match.lastgroup if match["ticks"] is None else "fence"
        if kind == "zitat_absatz" and not _is_paragraph(text, match):
            search_from = match.end()
            continue
        _inline(text, plain_from, match.start(), regions, kinds)
        end = _block(text, match, kind, regions, kinds)
        plain_from = search_from = end
        if end == len(text):
            break
    _inline(text, plain_from, len(text), regions, kinds)
    return Marks(tuple(regions), kinds)


def _block(text, match, kind, regions, kinds) -> int:
    """Bereiche einer Blockmarke anhängen; liefert ihr Ende."""
    if kind == "fence":
        return _fence(text, match, regions, kinds)
    if kind == "zitat_absatz":
        kinds[kind] += 1
        regions.append(Region(match.start(), match.end(), QUOTE))
        return match.end()
    return _tagged(text, match, kind, regions, kinds)


def _fence(text, match, regions, kinds) -> int:
    ticks = match["ticks"]
    closing = re.compile(
        rf"^[ \t]*{re.escape(ticks[0])}{{{len(ticks)},}}[ \t]*(?:\n|$)",
        re.MULTILINE,
    )
    close = closing.search(text, match.end())
    if close is None:
        kinds["zaun_offen"] += 1
        regions.append(Region(match.start(), len(text), UNKLAR))
        return len(text)
    kinds["zaun"] += 1
    regions.append(Region(match.start(), close.end(), TECHNIK))
    return close.end()


def _tagged(text, match, kind, regions, kinds) -> int:
    """Hülle oder ``<zitat>``: Tags technik, Inhalt ``quote``."""
    close = _CLOSING_TAGS[kind].search(text, match.end())
    if close is None:
        kinds[f"{kind}_offen"] += 1
        regions.append(Region(match.start(), len(text), UNKLAR))
        return len(text)
    kinds[kind] += 1
    regions.append(Region(match.start(), match.end(), TECHNIK))
    if close.start() > match.end():
        regions.append(Region(match.end(), close.start(), QUOTE))
    regions.append(Region(close.start(), close.end(), TECHNIK))
    return close.end()


def _is_paragraph(text: str, match: re.Match) -> bool:
    """Die ``>``-Zeilen bilden einen ganzen Absatz."""
    before = match.start() == 0 or _BLANK_BEFORE.search(
        text, 0, match.start()
    )
    after = match.end() == len(text) or _BLANK_AFTER.match(
        text, match.end()
    )
    return bool(before and after)


def _inline(text, start, end, regions, kinds) -> None:
    """Anführungen im Text zwischen Blockmarken; Backticks bleiben
    übriger Text."""
    plain_from = start
    for match in _INLINE.finditer(text, start, end):
        if match[0].startswith("`"):
            continue
        long = len(match[0]) >= QUOTE_MIN_CHARS
        if match.start() > plain_from:
            regions.append(Region(plain_from, match.start(), PLAIN))
        kinds["anfuehrung_lang" if long else "anfuehrung_kurz"] += 1
        regions.append(
            Region(match.start(), match.end(), QUOTE if long else SHORT)
        )
        plain_from = match.end()
    if end > plain_from:
        regions.append(Region(plain_from, end, PLAIN))
