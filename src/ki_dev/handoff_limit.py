"""Reiner Kern der Größengrenzen gerenderter Arbeitsübergaben.

Zählt Unicode-Zeichen (``len``) des tatsächlich gerenderten Basistexts
einschließlich Leerzeichen und Zeilenumbrüchen und rendert die
Diagnose. Keine Ein-/Ausgabe: Grenze und Anteile bekommt der Kern als
Daten; die Konfiguration liest ``handoff_limit_config``. Leitlinien- und
Prüfberichtsblock sowie der Vorlaufbefund der Korrektur gehören nicht
zur Basis. Der Leitlinienblock hat eine
eigene, optionale Grenze (``[guidelines] max_chars``).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

CONFIG_TABLE = "tool.ki-dev.handoff"
CONFIG_KEY = "base_max_chars"
DEFAULT_BASE_MAX_CHARS = 5000
REPO_ORIGIN = f"{CONFIG_TABLE}.{CONFIG_KEY}"
"""Herkunft der Grenze aus ``pyproject.toml`` oder dem Vorgabewert."""


class BaseLimit(NamedTuple):
    """Basisgrenze und ihre Herkunft für die Diagnose: ``NAME.toml:
    handoff.base_max_chars`` (Ablauf) oder :data:`REPO_ORIGIN`."""

    chars: int
    origin: str

MAX_DIAGNOSIS_CHARS = 1000


class HandoffBaseTooLongError(ValueError):
    """Gerenderte Basisübergabe überschreitet die Grenze (Exit 2).

    ``fields`` sind die veränderlichen Anteile (Feldname, Zeichenzahl)
    ohne Rohtexte. Der übrige feste Text wird, sofern bestimmbar,
    als eigener Anteil in der Diagnose aufgeführt. ``origin`` nennt,
    woher die Grenze stammt (:class:`BaseLimit`).
    """

    def __init__(
        self,
        actual: int,
        limit: int,
        fields: Sequence[tuple[str, int]],
        origin: str,
    ) -> None:
        self.actual = actual
        self.limit = limit
        self.fields = tuple(fields)
        self.origin = origin
        super().__init__(self.diagnosis())

    def diagnosis(self, note: str = "") -> str:
        """Höchstens ``MAX_DIAGNOSIS_CHARS`` Zeichen; ``note`` ist ein
        kurzer fester Zusatz des Aufrufers."""
        head = (
            f"Basisübergabe zu lang: {self.actual} Zeichen, Grenze "
            f"{self.limit} ({self.origin}); keine "
            "Übergabe, keine Kürzung."
        )
        tail = f" {note}" if note else ""
        budget = MAX_DIAGNOSIS_CHARS - len(head) - len(tail)
        shares = _share_text(self.fields, self.actual, budget)
        return head + shares + tail


class GuidelineBlockTooLongError(ValueError):
    """Leitlinienblock überschreitet die Grenze des Repos (Exit 2).

    ``sections`` sind (Quelle#ID, Zeichenzahl) ohne Regeltext;
    ``preamble`` zählt den Text des Blocks vor den Abschnitten.
    """

    def __init__(
        self,
        preamble: int,
        sections: Sequence[tuple[str, int]],
        limit: int,
    ) -> None:
        in_sections = sum(size for _, size in sections)
        actual = preamble + in_sections
        head = (
            f"Leitlinienblock zu lang: {actual} Zeichen, "
            f"Grenze {limit} ([guidelines] max_chars); keine "
            "Übergabe, keine Kürzung. "
            f"Vorspann {preamble}."
        )
        budget = MAX_DIAGNOSIS_CHARS - len(head)
        super().__init__(
            head + _share_text(sections, in_sections, budget)
        )


def check_guideline_length(
    preamble: int, sections: Sequence[tuple[str, int]], limit: int
) -> None:
    """Gleich der Grenze ist zulässig, größer nicht."""
    if preamble + sum(size for _, size in sections) > limit:
        raise GuidelineBlockTooLongError(preamble, sections, limit)


def check_base_length(
    text: str, limit: BaseLimit, fields: Sequence[tuple[str, int]]
) -> None:
    """Gleich der Grenze ist zulässig, größer nicht."""
    actual = len(text)
    if actual > limit.chars:
        raise HandoffBaseTooLongError(
            actual, limit.chars, fields, limit.origin
        )


def _share_text(
    fields: Sequence[tuple[str, int]], actual: int, budget: int
) -> str:
    """Größte Anteile zuerst, soweit sie ins Budget passen."""
    shares = list(fields)
    fixed = actual - sum(size for _, size in fields)
    if fields and fixed > 0:
        shares.append(("fester Text", fixed))
    ranked = [f"{name} {size}" for name, size in _largest_first(shares)]
    for count in range(len(ranked), 0, -1):
        text = _share_line(ranked, count)
        if len(text) <= budget:
            return text
    return ""


def _largest_first(
    fields: Sequence[tuple[str, int]],
) -> list[tuple[str, int]]:
    return sorted(fields, key=lambda item: -item[1])


def _share_line(ranked: list[str], count: int) -> str:
    omitted = len(ranked) - count
    marker = f" (+{omitted} weitere)" if omitted else ""
    return f" Anteile (Zeichen): {', '.join(ranked[:count])}{marker}."
