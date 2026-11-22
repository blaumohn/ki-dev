"""I/O-Grenze der Übergaben: Ablauf, Grenzen, Leitlinien
und Transport des Boten laden; Fehler werden zu Exitcodes."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO, NoReturn

import typer

from ki_dev.adapter.manual import Console
from ki_dev.flow.model import Flow, FlowError, Turn
from ki_dev.flow.review_flow import load_review_flow
from ki_dev.handoff.exits import fail
from ki_dev.handoff.package import PackageOps, load_package_ops
from ki_dev.handoff.turn import bind_flow
from ki_dev.handoff_limit_config import (
    LimitConfigInvalidError,
    LimitConfigReadError,
    load_base_max_chars,
)
from ki_dev.ops.checks.preflight import (
    PreflightConfig,
    load_preflight_config,
)
from ki_dev.ops.context.feedback import load_feedback_max_chars
from ki_dev.ops.context.guideline_config import (
    GuidelineConfigError,
)
from ki_dev.ops.context.guidelines import (
    GuidelineContractError,
    GuidelineDocument,
    GuidelineSection,
    select_guidelines,
    validate_guideline_roles,
)
from ki_dev.ops.context.guidelines_source import (
    GuidelineSourceError,
    load_guidelines,
)
from ki_dev.runner.turns import declared_turns


def bound_flow(name: str) -> tuple[Flow, PackageOps]:
    """Ablauf an der I/O-Grenze laden, an die eingesteckten
    Felder und Kontextbausteine binden und die Ops seines Pakets
    laden; ein ungültiger mitgelieferter Ablauf ist ein Programmfehler
    (Exit 1)."""
    try:
        flow = load_review_flow(name).flow
        bind_flow(flow)
        return flow, load_package_ops(flow)
    except FlowError as exc:
        fail(f"Ablauf {name} ungültig: {exc}", code=1)

def base_limit() -> int:
    """Basisgrenze vor jeder Schreibwirkung lesen (Exit 2 ungültig,
    Exit 1 nicht lesbar)."""
    try:
        return load_base_max_chars(Path.cwd())
    except LimitConfigInvalidError as exc:
        fail(str(exc), code=2)
    except LimitConfigReadError as exc:
        fail(str(exc), code=1)

def selected_guidelines(
    documents: tuple[GuidelineDocument, ...], role: str
) -> tuple[GuidelineSection, ...]:
    """Auswahl für eine qualifizierte Turn-Kennung des Ablaufs."""
    return select_guidelines(documents, role)

def guideline_choice(
    flow: Flow,
) -> Callable[[Turn], tuple[GuidelineSection, ...]]:
    """Leitlinien anhand der deklarierten Turn-Schlüssel auswählen.

    Vor Vorlauf und Schreibwirkungen werden alle Quellen geprüft.
    Rollen fremder Phasen sind erlaubt; unbekannte Turns einer Phase
    dieses Ablaufs verletzen den Vertrag.
    """
    turns = declared_turns(flow)
    if not any("guidelines" in turn.context for turn in turns):
        return lambda _turn: ()
    documents = guideline_documents()
    keys = {turn.key for turn in turns if turn.key is not None}
    try:
        validate_guideline_roles(documents, keys, flow.phases)
        chosen = {
            turn.key: selected_guidelines(documents, turn.key)
            for turn in turns
            if turn.key is not None
            and "guidelines" in turn.context
        }
    except GuidelineContractError as exc:
        _contract_failure(exc)
    return lambda turn: chosen.get(turn.key, ())

def guideline_documents() -> tuple[GuidelineDocument, ...]:
    """Quellen laden. Fehlend/unlesbar: Exit 1; kein UTF-8, ungültiges
    YAML oder Vertragsverletzung: Exit 2. Diagnosen nennen Datei,
    Feldpfad und ggf. Zeile, nie Regeltexte.
    """
    try:
        return load_guidelines(Path.cwd())
    except GuidelineConfigError as exc:
        fail(str(exc), code=1)
    except GuidelineSourceError as exc:
        fail(f"Leitlinienquelle nicht lesbar: {exc}", code=1)
    except GuidelineContractError as exc:
        _contract_failure(exc)

def _contract_failure(exc: GuidelineContractError) -> NoReturn:
    problems = "\n".join(f"  {problem}" for problem in exc.problems)
    fail(
        f"Leitlinienquelle ungültig: {exc.source}\n{problems}",
        code=2,
    )

def feedback_limit() -> int:
    return load_feedback_max_chars(Path.cwd())

def project_preflight_config() -> PreflightConfig:
    """Nur bei Steuerfeldern geladen; Fehler bleiben Exit 2."""
    return load_preflight_config(Path.cwd())

def stdin_binary() -> BinaryIO:
    return sys.stdin.buffer

# Transport des Boten: Eingabe auf stdout, Antwort aus Datei
# oder stdin.

CONSOLE = Console(
    lambda text: typer.echo(text, nl=False), lambda: stdin_binary()
)

def progress(line: str) -> None:
    # stderr: stdout trägt nur die Übergabe (``> uebergabe.txt``).
    typer.echo(line, err=True)
