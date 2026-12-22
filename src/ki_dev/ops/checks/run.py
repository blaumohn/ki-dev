"""Vorlauf einer Übergabe: Konfiguration laden, Optionen anwenden,
laufen lassen, Ergebnis als Bericht oder Befund.

Die Operation ``checks`` des Planungsablaufs. Ein bestandener Vorlauf
liefert den Bericht, ein gescheiterter den Befund für die
Reparaturnachricht; welches Ereignis daraus folgt, sagt das Ergebnis.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple

from ki_dev.deltas.command import DeltaCommandError
from ki_dev.ops.checks.empty import resolve_run_base, run_delta_empty
from ki_dev.ops.checks.findings import (
    empty_finding,
    execution_error_finding,
    repair_finding,
)
from ki_dev.ops.checks.options import apply_preflight_options
from ki_dev.ops.checks.preflight import (
    PreflightConfig,
    PreflightExecutionError,
    PreflightReport,
    load_preflight_config,
    run_preflight,
)
from ki_dev.ops.checks.preflight_config import CommandRunner


class ChecksOutcome(NamedTuple):
    """``failure`` ist der Reparaturbefund; ``None`` heißt bestanden
    (dann liegt ``report`` vor)."""

    report: PreflightReport | None
    failure: str | None
    empty: bool = False
    run_base: object = None

    @property
    def event(self) -> str:
        """Ereignis des Zustands, der den Vorlauf ausführt."""
        if self.empty:
            return "checks_empty"
        if self.failure is not None:
            return "checks_failed"
        if self.report is not None and self.report.partial:
            return "checks_partial"
        return "checks_passed"


def run_checks(
    project_root: Path,
    extra: Mapping[str, tuple[str, ...]],
    skip: Mapping[str, str],
    progress: Callable[[str], None],
    run_base: object = None,
    *,
    parallel: int,
    config: PreflightConfig | None = None,
    command_runner: CommandRunner | None = None,
    all_stages: bool = False,
) -> ChecksOutcome:
    """Vorlauf für den Prüfgegenstand implement; der Bead ist bereits
    validiert. Die Konfiguration wird vollständig geprüft, bevor der
    erste Korrekturbefehl läuft (kein Schreibeffekt vor dieser
    Prüfung); ein Aufruffehler (``PreflightOptionError``) und eine
    ungültige Konfiguration (``PreflightConfigError``) gehen
    unverändert weiter. ``all_stages`` führt auch die Prüfungen der
    Stufe final aus (Schlussvorlauf); ``parallel`` begrenzt die
    gleichzeitigen Prüfungen."""
    config = apply_preflight_options(
        config or load_preflight_config(project_root), extra, skip
    )
    try:
        run_base = resolve_run_base(project_root, run_base)
        if run_delta_empty(project_root, run_base):
            return ChecksOutcome(
                None, empty_finding(), empty=True, run_base=run_base
            )
    except DeltaCommandError as exc:
        return ChecksOutcome(
            None, f"Laufdelta nicht prüfbar: {exc}", run_base=run_base
        )
    try:
        report = run_preflight(
            config, project_root, progress, parallel=parallel,
            all_stages=all_stages,
            **({"command_runner": command_runner}
               if command_runner is not None else {}),
        )
    except PreflightExecutionError as exc:
        return ChecksOutcome(
            None, execution_error_finding(exc), run_base=run_base
        )
    if not report.valid:
        return ChecksOutcome(
            report, repair_finding(report, config), run_base=run_base
        )
    return ChecksOutcome(report, None, run_base=run_base)
