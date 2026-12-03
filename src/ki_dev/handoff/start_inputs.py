"""Eingaben eines Laufs vor dem ersten Agentenaufruf prüfen: Quellen
des Vorgangs, ``recheck.stdin_file`` und Programme der Prüfbefehle.

Welche Prüfung gilt, folgt aus den Ablaufdaten: Bausteine der
Übergaben und Bindungen an Vorlauf und Nachprüfung. Alle Befunde werden
gemeinsam gemeldet, je Befund eine Zeile.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ki_dev.flow.model import Flow
from ki_dev.handoff.package import Call
from ki_dev.handoff.setup_check import SetupError
from ki_dev.ops.checks import FINAL, PREFLIGHT
from ki_dev.ops.checks.preflight import _program
from ki_dev.ops.checks.preflight_config import (
    CommandSpec,
    PreflightConfigError,
)
from ki_dev.ops.checks.recheck import RECHECK, stdin_problem
from ki_dev.ops.checks.source import ResolvedPreflight
from ki_dev.ops.context.bead_input import BeadInput, validate_bead_input
from ki_dev.ops.context.beads_reader import bead_exists
from ki_dev.ops.context.beads_scope import bead_ref_id, project_prefix
from ki_dev.runner.turns import declared_turns

_HEADLINE = "Eingaben des Laufs fehlen, der Lauf startet nicht:"
_SOURCE_BLOCK = "source_refs"
_SOURCE_FIELD = "metadata.handoff.source_refs"
_SOURCE_REMEDY = "Abhilfe: Verweis berichtigen oder Eintrag entfernen."

Resolve = Callable[[], ResolvedPreflight]


def check_inputs(
    flow: Flow, issue: BeadInput, call: Call, resolve_checks: Resolve,
    workdir: Path,
) -> None:
    """Quellen, Dateien und Programme prüfen; ein ``SetupError`` nennt
    alle Befunde. Andere Fehler beim Lesen eines Vorgangs bleiben
    ``BeadsReadError``."""
    findings = check_sources(flow, issue, workdir)
    findings += check_programs(flow, call, resolve_checks, workdir)
    if findings:
        raise SetupError(_HEADLINE, findings)


def check_sources(
    flow: Flow, issue: BeadInput, workdir: Path,
) -> list[str]:
    """Fehlende Quellen, wenn eine Übergabe des Ablaufs sie nennt. Ein
    fehlendes oder ungültiges Feld meldet die Prüfung der Übergabe."""
    if not any(
        _SOURCE_BLOCK in turn.context for turn in declared_turns(flow)
    ):
        return []
    if validate_bead_input(issue, require={"source_refs"}):
        return []
    findings = []
    for index, ref in enumerate(issue.source_refs):
        if problem := _source_problem(ref, issue.id, workdir):
            findings.append(
                f"- {_SOURCE_FIELD}[{index}]: {ref!r}: {problem}. "
                f"{_SOURCE_REMEDY}"
            )
    return findings


def _source_problem(ref: str, own_id: str, workdir: Path) -> str | None:
    """Nur eindeutige Verweise sind prüfbar; alles andere gilt."""
    if any(char.isspace() for char in ref):
        return None  # Freitext
    if bead_id := bead_ref_id(ref, own_id):
        return _bead_problem(bead_id, own_id, workdir)
    path = ref.partition("#")[0]
    if _is_relative_path(path) and not _exists(workdir / path):
        return "Datei oder Ordner fehlt im Arbeitsordner"
    return None


def _bead_problem(
    bead_id: str, own_id: str, workdir: Path,
) -> str | None:
    if project_prefix(bead_id) != project_prefix(own_id):
        return None  # anderes Projekt
    if bead_exists(bead_id, workdir):
        return None
    return f"Vorgang {bead_id} gibt es nicht"


def _is_relative_path(path: str) -> bool:
    """Relativer Pfad mit Schrägstrich ohne ``~`` am Anfang und ohne
    ``@``, ``:`` (auch ``git:`` und URLs) oder ``..`` an beliebiger
    Stelle."""
    return (
        "/" in path
        and not path.startswith(("/", "~"))
        and "@" not in path
        and ":" not in path
        and ".." not in path
    )


def _exists(path: Path) -> bool:
    try:
        path.stat()
    except OSError:
        return False
    return True


def check_programs(
    flow: Flow, call: Call, resolve_checks: Resolve, workdir: Path,
) -> list[str]:
    """``recheck.stdin_file`` und, ohne Container, die Programme der
    Prüfbefehle. Eine fehlende Tabelle ``[recheck]`` und eine fehlende
    oder ungültige Prüfliste melden die zuständigen Stellen."""
    bound = {binding.do for binding in flow.bindings.values()}
    recheck = call.recheck if RECHECK in bound else None
    findings = []
    if recheck is not None and (problem := stdin_problem(recheck)):
        findings.append(
            f"- recheck.stdin_file: {problem}. Abhilfe: Datei "
            "bereitstellen oder den Eintrag im Profil ändern."
        )
    if call.command_runner is not None:
        return findings  # im Container zählt dessen PATH
    if recheck is not None:
        findings += _program_findings(
            "recheck.argv", recheck.argv[0], workdir
        )
    if bound & {PREFLIGHT, FINAL}:
        for source, spec in _commands(resolve_checks):
            findings += _program_findings(
                f"{source}, {spec.name!r}: argv", spec.argv[0], workdir
            )
    return findings


def _commands(resolve_checks: Resolve) -> list[tuple[str, CommandSpec]]:
    """Wirksame Korrekturen und Prüfungen mit ihrer Herkunft."""
    try:
        resolved = resolve_checks()
    except PreflightConfigError:
        return []  # fehlt oder ungültig: meldet der bisherige Weg
    config = resolved.config
    corrections = f"Korrektur ({resolved.source})"
    checks = f"Prüfung ({resolved.source})"
    return [
        *((corrections, spec) for spec in config.corrections),
        *((checks, spec) for spec in config.checks),
    ]


def _program_findings(
    field: str, program: str, workdir: Path,
) -> list[str]:
    # Pfade können erst im Lauf entstehen.
    if "/" in program or _program(workdir, program) is not None:
        return []
    return [
        f"- {field}[0]: Programm {program!r} nicht im PATH gefunden. "
        "Abhilfe: Programm installieren oder den Befehl ändern."
    ]
