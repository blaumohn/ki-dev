"""Eltern-Abschnitte der Übergaben: je Eltern-Vorgang Ziel und Idee
oder die Meldung, dass der Abschnitt fehlt; dazu die Schreibregel."""

from __future__ import annotations

from ki_dev.flow.templates import lines as lines_of
from ki_dev.flow.templates import render
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.contract import (
    PARENT_CONTEXT_MAX_CHARS,
    TEXTS,
    one_line,
)
from ki_dev.ops.context.turn_input import TurnInput


def parent_sections(turn: TurnInput) -> list[str]:
    """Baustein: Einleitung, dann je Eltern-Vorgang ein Teil; ohne
    Eltern-Vorgang leer."""
    if not turn.issue.parent_context:
        return []
    lines = ["", *lines_of(TEXTS, "parent-intro")]
    for parent_id, context in turn.issue.parent_context:
        lines += ["", _section(parent_id, context)]
    return lines


def parent_context_rule(_turn: TurnInput) -> str:
    """Feld ``parent_context_rule``: wer Kinder anlegt, schreibt den
    Abschnitt."""
    return render(
        TEXTS, "parent-context-rule", limit=PARENT_CONTEXT_MAX_CHARS
    )


def parent_section_sizes(issue: BeadInput) -> list[tuple[str, int]]:
    """Zeichenanteile je Eltern-Vorgang für die Basisgrenze."""
    sizes = []
    for index, (parent_id, context) in enumerate(issue.parent_context):
        if context is None:
            size = len(_section(parent_id, context))
        else:
            size = len(one_line(parent_id)) + len(one_line(context))
        sizes.append((f"parent_context[{index}]", size))
    return sizes


def _section(parent_id: str, context: str | None) -> str:
    if context is None:
        return render(TEXTS, "parent-missing", id=one_line(parent_id))
    return render(
        TEXTS,
        "parent-section",
        id=one_line(parent_id),
        context=one_line(context),
    )
