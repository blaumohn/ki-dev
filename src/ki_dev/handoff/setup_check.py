"""Einrichtung des Ziel-Repos vor dem ersten Agentenaufruf prüfen.

Welche Teile nötig sind, folgt aus den Ablaufdaten: Beads-Zugriff der
Rollen, Bausteine der Übergaben und Bindungen an den Vorlauf. Fehlende
Teile werden gesammelt und gemeinsam gemeldet, je Befund eine Zeile.
Ungültigen Inhalt vorhandener Dateien melden die zuständigen Leser.
"""

from __future__ import annotations

from pathlib import Path

from ki_dev.flow.model import Flow
from ki_dev.handoff.exits import fail
from ki_dev.ops.checks import FINAL, PREFLIGHT
from ki_dev.ops.checks.preflight_config import (
    CONFIG_FILE as PREFLIGHT_FILE,
)
from ki_dev.ops.checks.preflight_config import (
    CONFIG_TABLE as PREFLIGHT_TABLE,
)
from ki_dev.ops.checks.preflight_config import (
    PreflightConfigError,
    PreflightConfigMissing,
    load_preflight_config,
)
from ki_dev.ops.context.bead_limits import (
    LIMIT_PREFIX,
    TooLong,
    beads_config,
    missing_limits,
    too_long,
)
from ki_dev.ops.context.guideline_config import (
    CONFIG_FILE as GUIDELINE_FILE,
)
from ki_dev.ops.context.guideline_config import (
    EXAMPLE as GUIDELINE_EXAMPLE,
)
from ki_dev.ops.context.guideline_config import (
    GuidelineConfigError,
    declares_guidelines,
    load_guideline_sources,
)
from ki_dev.ops.context.guidelines_source import (
    is_shipped,
    shipped_resource,
)
from ki_dev.runner.role_beads import (
    any_role_uses_beads,
    any_role_writes_beads,
)
from ki_dev.runner.turns import declared_turns

_HEADLINE = "Einrichtung unvollständig, der Lauf startet nicht:"


class SetupError(ValueError):
    """Dem Start fehlt etwas; ``findings`` nennt alle Befunde."""

    def __init__(self, headline: str, findings: list[str]) -> None:
        super().__init__("\n".join([headline, *findings]))


def check_setup(flow: Flow, workdir: Path, has_tests: bool) -> None:
    """Alle nötigen Teile prüfen (``SetupError``). Fehlen die
    Repo-Parameter der Leitlinien, endet der Start wie deren Laden mit
    Exit 1."""
    findings = _beads_findings(flow, workdir)
    parameters, sources = _guideline_findings(flow, workdir)
    findings += parameters + sources
    if not has_tests:
        findings += _preflight_findings(flow, workdir)
    if not findings:
        return
    error = SetupError(_HEADLINE, findings)
    if parameters:
        fail(str(error), code=1)
    raise error


def check_lengths(flow: Flow, bead_id: str, workdir: Path) -> None:
    """Zu lange Felder des Vorgangs halten den Start (``SetupError``),
    außer eine Rolle darf Beads schreiben und ihn neu schneiden."""
    if any_role_writes_beads(flow):
        return
    findings = [
        _length_finding(bead_id, item)
        for item in too_long(bead_id, workdir)
    ]
    if findings:
        raise SetupError(
            "Vorgang zu lang, also falsch geschnitten (nicht kürzen); "
            "der Lauf startet nicht:",
            findings,
        )


def _beads_findings(flow: Flow, workdir: Path) -> list[str]:
    config = beads_config(workdir)
    if config is None:
        return [
            f"- {workdir}: Beads-Speicher fehlt. Abhilfe: bd init oder "
            "BEADS_DIR auf das .beads-Verzeichnis des Projekts setzen."
        ]
    if not any_role_uses_beads(flow):
        return []
    return [
        f"- {config.file}: {LIMIT_PREFIX}{field} {problem}. Abhilfe: "
        f"bd config set {LIMIT_PREFIX}{field} ZAHL"
        for field, problem in missing_limits(config.limits)
    ]


def _guideline_findings(
    flow: Flow, workdir: Path,
) -> tuple[list[str], list[str]]:
    """Befunde zu den Repo-Parametern und zu den genannten Quellen."""
    if not any(
        "guidelines" in turn.context for turn in declared_turns(flow)
    ):
        return [], []
    path = workdir / GUIDELINE_FILE
    example = GUIDELINE_EXAMPLE.replace("\n", " / ")
    if not path.exists():
        return [_parameter_finding("Datei fehlt")], []
    try:
        if not declares_guidelines(workdir):
            missing = _parameter_finding("Tabelle [guidelines] fehlt")
            return [missing], []
        sources = load_guideline_sources(workdir)
    except GuidelineConfigError:
        return [], []  # ungültig: meldet das Laden der Leitlinien
    return [], [
        f"- {source.path}: in {GUIDELINE_FILE} unter sources "
        "genannt, Datei fehlt. Abhilfe: Datei anlegen oder den "
        f"Eintrag entfernen (ohne Leitlinien: {example})."
        for source in sources
        if not is_shipped(source)
        and not (workdir / source.path).exists()
    ] + [
        f"- {GUIDELINE_FILE}: guidelines.sources[{index}].shipped: "
        f"{source.path} wird von ki-dev nicht ausgeliefert. Abhilfe: "
        "Eintrag entfernen."
        for index, source in enumerate(sources)
        if is_shipped(source) and shipped_resource(source) is None
    ]


def _parameter_finding(problem: str) -> str:
    # Das Beispiel bleibt mehrzeilig, damit es kopierbar ist.
    return (
        f"- {GUIDELINE_FILE}: {problem}. Abhilfe, Beispiel ohne "
        f"Leitlinien:\n{GUIDELINE_EXAMPLE}"
    )


def _preflight_findings(flow: Flow, workdir: Path) -> list[str]:
    if not any(
        binding.do in (PREFLIGHT, FINAL)
        for binding in flow.bindings.values()
    ):
        return []
    try:
        load_preflight_config(workdir)
    except PreflightConfigMissing:
        return [
            f"- {PREFLIGHT_FILE}: Tabelle {PREFLIGHT_TABLE} fehlt. "
            f"Abhilfe: [[{PREFLIGHT_TABLE}.checks]] anlegen oder "
            "[[tests]] im Profil setzen."
        ]
    except PreflightConfigError:
        return []  # ungültig: meldet das Auflösen des Vorlaufs
    return []


def _length_finding(bead_id: str, item: TooLong) -> str:
    hint = f" {item.hint}" if item.hint else ""
    return (
        f"- {bead_id}: {item.field} hat {item.chars} Zeichen, Grenze "
        f"{item.limit} ({LIMIT_PREFIX}{item.field}).{hint}"
    )
