"""Leitlinienauswahl der Beads über die Auswahl nach Rolle legen.

Reiner Kern ohne I/O: Die Ebenen (Wurzel der Elternkette bis zum Bead)
kommen gelesen herein; die nähere Ebene gewinnt.
"""

from __future__ import annotations

from collections.abc import Sequence

from ki_dev.ops.context.bead_input import GuidelineLevel
from ki_dev.ops.context.guidelines import (
    GuidelineDocument,
    GuidelineSection,
)

_FIELD = "metadata.handoff.guidelines"


def level_problems(
    documents: tuple[GuidelineDocument, ...],
    levels: Sequence[GuidelineLevel],
) -> tuple[str, ...]:
    """Unbekannte Quellen und Abschnitts-IDs sowie IDs in add und
    remove derselben Ebene, je mit Bead-ID und Feldpfad; nie mit
    Regeltext."""
    known = {
        str(document.source.path): {
            section_id for section_id, _ in document.sections
        }
        for document in documents
    }
    problems: list[str] = []
    for level in levels:
        for source, (add, remove) in level.choice.items():
            where = f"Bead {level.bead_id}: {_FIELD}[{source}]"
            if source not in known:
                problems.append(f"{where}: unbekannte Leitlinienquelle")
                continue
            problems += _unknown_ids(where, "add", add, known[source])
            problems += _unknown_ids(
                where, "remove", remove, known[source]
            )
            problems += [
                f"{where}.remove[{index}]: auch in add"
                for index, section_id in enumerate(remove)
                if section_id in add
            ]
    return tuple(problems)


def _unknown_ids(
    where: str, kind: str, ids: tuple[str, ...], known: set[str]
) -> list[str]:
    return [
        f"{where}.{kind}[{index}]: unbekannte Abschnitts-ID"
        for index, section_id in enumerate(ids)
        if section_id not in known
    ]


def apply_levels(
    documents: tuple[GuidelineDocument, ...],
    selected: tuple[GuidelineSection, ...],
    levels: Sequence[GuidelineLevel],
) -> tuple[GuidelineSection, ...]:
    """Auswahl nach Rolle um die Ebenen ergänzen: je Ebene erst add
    vereinigen, dann remove abziehen. Das Ergebnis folgt der Quellen-
    und Abschnittsreihenfolge der Dokumente. Ohne Ebenen bleibt
    ``selected`` unverändert."""
    if not levels:
        return selected
    chosen = {(section.source, section.id) for section in selected}
    for level in levels:
        for source, (add, remove) in level.choice.items():
            chosen |= {(source, section_id) for section_id in add}
            chosen -= {(source, section_id) for section_id in remove}
    return tuple(
        GuidelineSection(source, section_id, text)
        for document in documents
        for source in (str(document.source.path),)
        for section_id, text in document.sections
        if (source, section_id) in chosen
    )
