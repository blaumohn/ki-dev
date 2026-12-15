"""Teile einer Sitzung: dieselbe Claude-ID in mehreren Projektordnern.

Läuft eine Claude-Sitzung in einer zweiten Umgebung weiter (etwa
erst im Container unter ``/workspace/NAME``, dann lokal), liegt ihre
ID in zwei Projektordnern. Jede Quelle ist dann ein eigener Teil;
nichts wird zusammengeführt. Codex kennt keine Teile, dort bleibt
eine doppelte ID mehrdeutig.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from .session_activity import raw_activity_bounds
from .session_transcript import TranscriptError

PARTED_AGENTS = frozenset({"claude"})


class SessionPartsError(TranscriptError):
    """Die ID liegt in mehreren Teilen; gelesen wird nur je Teil."""

    def __init__(self, agent: str, count: int) -> None:
        super().__init__(
            (
                f"{agent}-Sitzung liegt in {count} Teilen "
                "(je Projektordner einer)",
            )
        )
        self.count = count


def source_project(agent: str, path: Path) -> str | None:
    """Projektordner einer Claude-Quelle, bei Codex ``None``."""
    return path.parent.name if agent in PARTED_AGENTS else None


def part_numbers(
    agent: str, sources: Sequence[tuple[str, Path]]
) -> dict[Path, int]:
    """Teilnummer je Quelle einer mehrfach abgelegten ID.

    Gezählt wird ab 1 nach frühester Rohzeit, Quellen ohne belastbare
    Zeit zuletzt, bei Gleichstand nach Ordnername. Eine ID mit nur
    einer Quelle und Anbieter ohne Teile erhalten keine Nummer.
    Liest die Quellen; ``OSError`` geht an den Aufrufer.
    """
    if agent not in PARTED_AGENTS:
        return {}
    groups: dict[str, list[Path]] = defaultdict(list)
    for session_id, path in sources:
        groups[session_id].append(path)
    numbers: dict[Path, int] = {}
    for paths in groups.values():
        if len(paths) < 2:
            continue
        ordered = sorted(paths, key=lambda p: _order_key(agent, p))
        numbers.update({p: n for n, p in enumerate(ordered, 1)})
    return numbers


def _order_key(agent: str, path: Path) -> tuple[int, float, str]:
    bounds = raw_activity_bounds(agent, path.read_bytes())
    if bounds is None:
        return (1, 0.0, path.parent.name)
    return (0, bounds.earliest.timestamp(), path.parent.name)
