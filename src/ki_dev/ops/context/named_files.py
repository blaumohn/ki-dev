"""Größenmaß eines Vorgangs: die Zahl verschiedener Dateinamen, die er
in description, design und acceptance_criteria nennt.

Die Zählung ist deterministisch; das Urteil über die Größe trifft die
prüfende Rolle nach der Regel ihrer Vorlage. Die Schwellen stehen im
Profil unter ``limits.flow`` (:data:`JUSTIFY`, :data:`SPLIT`); der Code
kennt keinen Standardwert.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from ki_dev.flow.model import FlowError
from ki_dev.flow.templates import render, text
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.contract import TEXTS
from ki_dev.ops.context.turn_input import TurnInput

JUSTIFY = "named_files_justify"
"""Untere Schwelle: ab ihr ist die Wahl des Schnitts zu begründen."""
SPLIT = "named_files_split"
"""Obere Schwelle: ab ihr ist „kein Schnitt nötig“ kein PASS."""

FILE_NAME = re.compile(
    r"(?<![\w./-])(?:[\w.-]+/)*"
    r"([\w-]+(?:\.[\w-]+)*\.(?:py|toml|txt|md|yaml|yml|sh|json))(?!\w)"
)
"""Zählregel R2: Gruppe 1 ist der Dateiname ohne Pfad."""

LEVELS = ("keine", "begründen", "kein PASS ohne Schnitt")
"""Stufen des Größenmaßes, aufsteigend."""


def named_files(issue: BeadInput) -> frozenset[str]:
    """Verschiedene Dateinamen (ohne Pfad), die der Vorgang nennt."""
    fields = (
        issue.description, issue.design, issue.acceptance_criteria,
    )
    return frozenset(
        match.group(1)
        for value in fields
        if value
        for match in FILE_NAME.finditer(value)
    )


def named_file_thresholds(
    flow_limits: Mapping[str, object],
) -> tuple[int, int] | None:
    """Schwellen (begründen, kein PASS ohne Schnitt) aus
    ``limits.flow``; ``None``, wenn beide fehlen: dann entfällt der
    Größenbefund. Eine halbe oder widersprüchliche Angabe ist ein
    Fehler mit Feldpfad, ohne Wert. Typ und Untergrenze prüft das
    Schema der Grenzen."""
    given = [name for name in (JUSTIFY, SPLIT) if name in flow_limits]
    if not given:
        return None
    if len(given) == 1:
        missing = SPLIT if given == [JUSTIFY] else JUSTIFY
        raise FlowError(f"limits.flow.{missing}: required")
    justify, split = flow_limits[JUSTIFY], flow_limits[SPLIT]
    assert isinstance(justify, int) and isinstance(split, int)
    if justify >= split:
        raise FlowError(
            f"limits.flow.{SPLIT}: muss größer als {JUSTIFY} sein"
        )
    return justify, split


def named_file_lines(turn: TurnInput) -> list[str]:
    """Baustein: Zahl der genannten Dateinamen, Schwellen und Stufe;
    ohne Schwellen die Zahl und kein Größenbefund."""
    count = len(named_files(turn.issue))
    thresholds = named_file_thresholds(turn.flow_limits)
    if thresholds is None:
        finding = text(TEXTS, "named-files-none")
    else:
        justify, split = thresholds
        finding = render(
            TEXTS, "named-files-level", justify=justify, split=split,
            level=_level(count, justify, split),
        )
    lines = render(TEXTS, "named-files", count=count, finding=finding)
    return ["", *lines.split("\n")]


def _level(count: int, justify: int, split: int) -> str:
    """Stufe bei ``count`` Dateinamen; die Grenzen schließen ein."""
    if count >= split:
        return LEVELS[2]
    if count >= justify:
        return LEVELS[1]
    return LEVELS[0]
