"""Befehle der Abnahmekriterien gegen die Prüfeinträge abgleichen und
den Stand für eine Übergabe darstellen. Die Erkennung der Befehle
bleibt bei :func:`criteria_without_checks`, der Regel der
Startprüfung."""

from __future__ import annotations

import shlex

from ki_dev.flow.templates import render
from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
)
from ki_dev.ops.context.checks import CheckList
from ki_dev.ops.context.contract import TEXTS, one_line
from ki_dev.ops.context.criteria_checks import criteria_without_checks


def criteria_command_lines(
    issue: BeadInput, checks: CheckList,
) -> list[str]:
    """Regel, wirksame Prüfeinträge und Befunde des aktuellen Stands."""
    text = render(
        TEXTS,
        "criteria-commands",
        source=one_line(checks.source),
        checks="\n".join(_entry_lines(checks)),
        findings="\n".join(_finding_lines(issue, checks)),
    )
    return ["", *text.split("\n")]


def _entry_lines(checks: CheckList) -> list[str]:
    if not checks.commands:
        return ["- keine Einträge"]
    return [
        f"- {one_line(spec.name)}: {shlex.join(spec.argv)}"
        for spec in checks.commands
    ]


def _finding_lines(issue: BeadInput, checks: CheckList) -> list[str]:
    """Je Befund eine Zeile. Nicht zerlegbare Kriterien halten die
    Übergabe nicht an: Ihre Form prüfen Review und Startprüfung, der
    Baustein nennt nur die Meldung."""
    try:
        findings = criteria_without_checks(issue, checks.commands)
    except BeadInputInvalidError as exc:
        problems = "; ".join(one_line(item) for item in exc.problems)
        return [f"- Abgleich nicht möglich: {problems}"]
    if not findings:
        return ["- keine Befunde"]
    return [f"- {one_line(finding)}" for finding in findings]
