"""Prüfbefehle des Vorlaufs in einer Übergabe darstellen."""

from __future__ import annotations

import shlex
from dataclasses import dataclass

from ki_dev.ops.checks.preflight_config import CommandSpec
from ki_dev.ops.context.contract import one_line


@dataclass(frozen=True)
class CheckList:
    """Prüfbefehle aus der aufgelösten Prüfquelle."""

    source: str
    commands: tuple[CommandSpec, ...]


def check_lines(checks: CheckList) -> list[str]:
    return [
        "", f"Prüfbefehle dieses Laufs aus {checks.source}:",
        *(_check_line(spec) for spec in checks.commands),
    ]


def _check_line(spec: CommandSpec) -> str:
    stage = (
        "final (Schlussvorlauf)" if spec.stage == "final"
        else "round (je Runde)"
    )
    command = shlex.join(spec.argv)
    skipped = (
        " (in diesem Aufruf ausgelassen)" if spec.skip_reason else ""
    )
    return (
        f"- {one_line(spec.name)}: {command} "
        f"[{stage}, Zeitgrenze {spec.timeout_s} s]{skipped}"
    )
