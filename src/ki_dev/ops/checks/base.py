"""Basisprüfung des Starts: Prüfbefehle des Profils auf dem noch
unveränderten Arbeitsstand, vor dem ersten Agentenaufruf.

Sie ist eine Voraussetzung des Starts, kein Vorlauf: Sie liefert
keinen Bericht an Agenten. Schreibwirkung wie ``run_preflight``
(Prozessaufrufe, Prüfartefakt).
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from pathlib import Path

from ki_dev.ops.checks import FINAL, PREFLIGHT
from ki_dev.ops.checks.findings import execution_error_finding
from ki_dev.ops.checks.preflight import (
    CommandSpec,
    PreflightConfig,
    PreflightExecutionError,
    PreflightReport,
    artifact_line,
    format_command_result,
    run_preflight,
)
from ki_dev.ops.checks.preflight_config import CommandRunner

HEADLINE = (
    "Prüfbefehle auf der unveränderten Basis rot; Start angehalten:"
)
REMEDY = (
    "Abhilfe: Basis reparieren oder base_check = false beim Eintrag in "
    "[[tests]] setzen, wenn der Vorgang die Prüfung grün machen soll."
)


class BaseCheckError(ValueError):
    """Die Basisprüfung ist nicht bestanden; der Start hält."""


def check_base(
    bound: Collection[str],
    specs: tuple[CommandSpec, ...] | None,
    workdir: Path,
    progress: Callable[[str], None],
    command_runner: CommandRunner | None,
    *,
    parallel: int,
) -> None:
    """Alle Prüfungen mit ``base_check`` aus beiden Stufen ausführen,
    höchstens ``parallel`` gleichzeitig.

    ``bound`` nennt die Operationen des Ablaufs. Ohne Vorlauf oder
    Schlussvorlauf und ohne Prüfungen aus dem Profil (``specs``
    ``None``) geschieht nichts.
    """
    if specs is None or not {PREFLIGHT, FINAL} & set(bound):
        return
    checks = tuple(spec for spec in specs if spec.base_check)
    if not checks:
        return
    try:
        report = run_preflight(
            PreflightConfig((), checks), workdir, progress,
            parallel=parallel, command_runner=command_runner,
            all_stages=True,
        )
    except PreflightExecutionError as exc:
        raise BaseCheckError(execution_error_finding(exc)) from exc
    if not report.valid:
        raise BaseCheckError(_message(report))


def _message(report: PreflightReport) -> str:
    failed = (
        format_command_result(item)
        for item in report.commands if item.status == "fail"
    )
    return "\n".join((HEADLINE, *failed, artifact_line(report), REMEDY))
