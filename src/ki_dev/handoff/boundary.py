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
from ki_dev.flow.templates import SHIPPED
from ki_dev.handoff.exits import fail
from ki_dev.handoff.options import PreflightRequest
from ki_dev.handoff.package import PackageOps
from ki_dev.handoff.turn import bind_package
from ki_dev.handoff_limit import check_guideline_length
from ki_dev.handoff_limit_config import (
    LimitConfigInvalidError,
    LimitConfigReadError,
    load_base_max_chars,
)
from ki_dev.ops.checks.options import apply_preflight_options
from ki_dev.ops.checks.preflight_config import PreflightConfigError
from ki_dev.ops.checks.source import ResolvedPreflight
from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
)
from ki_dev.ops.context.blocks import CHECK_BLOCKS
from ki_dev.ops.context.checks import CheckList
from ki_dev.ops.context.feedback import load_feedback_max_chars
from ki_dev.ops.context.guideline_config import (
    GuidelineConfigError,
    load_guideline_max_chars,
)
from ki_dev.ops.context.guideline_levels import (
    apply_levels,
    level_problems,
)
from ki_dev.ops.context.guidelines import (
    GuidelineContractError,
    GuidelineDocument,
    GuidelineSection,
    guideline_shares,
    select_guidelines,
    validate_guideline_entries,
    validate_guideline_roles,
)
from ki_dev.ops.context.guidelines_source import (
    GuidelineSourceError,
    is_shipped,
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
        return flow, bind_package(flow)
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
    flow: Flow, issue: BeadInput,
) -> Callable[[Turn, BeadInput], tuple[GuidelineSection, ...]]:
    """Leitlinien anhand der deklarierten Turn-Schlüssel auswählen,
    ergänzt um die Auswahl des Beads und seiner Eltern-Beads.

    Vor Vorlauf und Schreibwirkungen werden alle Quellen und die
    Auswahl des gelesenen Beads geprüft (``BeadInputInvalidError``);
    die Auswahl prüft den jeweils übergebenen Bead erneut. Rollen
    fremder Phasen sind erlaubt; unbekannte Turns einer Phase dieses
    Ablaufs verletzen den Vertrag. Ein Ablauf ohne Turn mit dem
    Baustein ``guidelines`` liest keine Quellen und wählt nichts.
    Ein Block über ``[guidelines] max_chars`` scheitert bei der Auswahl
    (``GuidelineBlockTooLongError``). Ausgelieferte Quellen gelten nur
    für mitgelieferte Abläufe (:func:`flow_documents`).
    """
    turns = declared_turns(flow)
    if not any("guidelines" in turn.context for turn in turns):
        return lambda _turn, _issue: ()
    documents = guideline_documents()
    own = flow_documents(flow, documents)
    max_chars = load_guideline_max_chars(Path.cwd())
    keys = {turn.key for turn in turns if turn.key is not None}
    guided = {
        turn.key
        for turn in turns
        if turn.key is not None and "guidelines" in turn.context
    }
    try:
        validate_guideline_roles(own, keys, flow.phases)
        validate_guideline_entries(own, guided)
        chosen = {
            turn.key: selected_guidelines(own, turn.key)
            if own or not documents else ()
            for turn in turns
            if turn.key is not None
            and "guidelines" in turn.context
        }
    except GuidelineContractError as exc:
        _contract_failure(exc)
    _check_levels(own, issue)

    def choose(
        turn: Turn, current: BeadInput
    ) -> tuple[GuidelineSection, ...]:
        _check_levels(own, current)
        sections = apply_levels(
            own, chosen.get(turn.key, ()),
            current.guideline_levels,
        )
        if max_chars is not None:
            shares = guideline_shares(sections)
            check_guideline_length(*shares, max_chars)
        return sections

    return choose

def flow_documents(
    flow: Flow, documents: tuple[GuidelineDocument, ...]
) -> tuple[GuidelineDocument, ...]:
    """Quellen für die Auswahl nach Rolle und nach Bead. Ersatzpfad:
    Turns eines eigenen Paketablaufs erhalten aus ausgelieferten Quellen
    nichts und brauchen dort keinen Eintrag; ihre Rollen arbeiten am
    Fach des Pakets, nicht am Ablaufentwurf. Für sie gilt die Quelle als
    nicht vorhanden: Eine Bead-Auswahl daraus ist eine unbekannte
    Leitlinienquelle."""
    if flow.root == SHIPPED:
        return documents
    return tuple(d for d in documents if not is_shipped(d.source))

def _check_levels(
    documents: tuple[GuidelineDocument, ...], issue: BeadInput
) -> None:
    problems = level_problems(documents, issue.guideline_levels)
    if problems:
        raise BeadInputInvalidError(problems, issue.id)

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

def handoff_checks(
    flow: Flow, resolve: Callable[[], ResolvedPreflight],
    request: PreflightRequest,
) -> CheckList | PreflightConfigError | None:
    """Prüfliste samt Optionen für Übergaben mit einem Baustein aus
    :data:`CHECK_BLOCKS`. Ein Fehler gilt für Übergaben, die einen
    davon nutzen, auch wenn der Aufruf eine andere erreicht."""
    turns = declared_turns(flow)
    if not any(CHECK_BLOCKS.intersection(t.context) for t in turns):
        return None
    try:
        resolved = resolve()
    except PreflightConfigError as exc:
        return exc
    effective = apply_preflight_options(
        resolved.config, request.extra, request.skip,
    )
    return CheckList(resolved.source, effective.checks)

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
