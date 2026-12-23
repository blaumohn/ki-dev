"""Übergaben und Projektionen für Tests über die Modulgrenzen."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import replace
from functools import cache
from pathlib import Path

from ki_dev.flow.model import Flow, Turn, load_flow_file
from ki_dev.flow.package import find_flow
from ki_dev.flow.review_flow import (
    ReviewFlow,
    load_review_flow,
    review_flow_files,
)
from ki_dev.flow_ops.review.write_answer import review_detail_limit
from ki_dev.handoff.boundary import guideline_choice
from ki_dev.handoff.options import (
    NO_PREFLIGHT_OPTIONS,
    PreflightRequest,
)
from ki_dev.handoff.package import load_package_ops
from ki_dev.handoff.projection import Output, Request, step_output
from ki_dev.handoff.turn import hand_over, require_valid
from ki_dev.handoff_limit import REPO_ORIGIN, BaseLimit
from ki_dev.ops.checks.preflight import PreflightReport
from ki_dev.ops.checks.preflight_config import CommandSpec
from ki_dev.ops.context.bead_input import BeadInput, validate_bead_input
from ki_dev.ops.context.blocks import state_turn
from ki_dev.ops.context.checks import CheckList
from ki_dev.ops.context.guidelines import (
    GuidelineDocument,
    GuidelineSection,
    select_guidelines,
)
from ki_dev.ops.context.turn_input import TurnInput
from tests.source_helpers import TRANSCRIPTS, verbatim_sources

# Pflichtfelder der Review-Antwort von ``-f implement`` ohne Befund.
REVIEW_FINDINGS = {
    "answers": dict.fromkeys(
        load_review_flow("implement").flow.review_questions,
        "nichts gefunden",
    ),
    "observations": [],
}

WRITE_STATES = ("map", "graph", "materialize", "implement")
"""Schreibübergaben der mitgelieferten Review-Abläufe (Phase)."""

REVIEW_STATES = tuple(f"{phase}.review" for phase in WRITE_STATES)

HANDOFF_STATES = WRITE_STATES + REVIEW_STATES
TEST_CHECKS = CheckList(
    "Testprofil", (CommandSpec("smoke", ("true",), 10),),
)


def flow_name(state: str) -> str:
    """Der Ablauf, zu dem ein Zustand gehört (``map.review`` →
    ``map``, ``cut`` → ``materialize``)."""
    return _phase_flows()[state.partition(".")[0]]


@cache
def _phase_flows() -> dict[str, str]:
    """Phase → Name des mitgelieferten Review-Ablaufs."""
    return {
        phase: name
        for name in review_flow_files().values()
        for phase in load_review_flow(name).flow.phases
    }


def phase_flow(state: str) -> ReviewFlow:
    """Der mitgelieferte Ablauf eines Zustands."""
    return load_review_flow(flow_name(state))


def validate_for(issue: BeadInput, state: str) -> tuple[str, ...]:
    """Formale Prüfung: ``require`` und Baustein ``criteria``
    der Übergabe aus dem mitgelieferten Ablauf."""
    (operation,) = phase_flow(state).flow.state(state).operations
    return validate_bead_input(
        issue,
        operation.require,
        criteria="criteria" in operation.context,
    )


def select_for(
    documents: Sequence[GuidelineDocument], state: str
) -> tuple[GuidelineSection, ...]:
    """Leitlinienwahl anhand des Turn-Schlüssels aus dem Ablauf."""
    return select_guidelines(
        tuple(documents),
        state_turn(phase_flow(state).flow, state).key,
    )


def turn_after(flow: ReviewFlow, source: str, event: str) -> Turn:
    """Übergabe nach genau dieser Kante (ohne Wächter)."""
    edge = flow.flow.candidates(source, event)[0]
    return edge.turn or state_turn(flow.flow, edge.target)


def render_handoff(
    issue: BeadInput,
    state: str,
    guidelines: Sequence[GuidelineSection] = (),
    base_max_chars: int | None = None,
    *,
    flow: ReviewFlow | None = None,
    reading_hint: str | None = None,
    report: PreflightReport | None = None,
    guards: frozenset[str] = frozenset(),
    pass_allowed: bool = True,
    relay: bool,
) -> str:
    """Übergabe des validierten Zustands. Ohne ``flow`` der
    mitgelieferte Ablauf des Zustands; ``guards`` sind die geltenden
    Wächter; ``pass_allowed``: PASS ist ein zulässiges Urteil (nicht
    im Teillauf); ``relay``: ein Bote überbringt die Übergabe."""
    flow = flow or phase_flow(state)
    require_valid(issue, flow.flow, state)
    subject = TurnInput(
        issue,
        flow.flow,
        state,
        relay=relay, subagents_locked=False,
        sources=verbatim_sources(issue, TRANSCRIPTS),
        guidelines=guidelines,
        reading_hint=reading_hint,
        report=report,
        checks=TEST_CHECKS,
        guards=guards,
        pass_allowed=pass_allowed,
        review_detail_limit=_detail_limit(flow.flow, state),
    )
    turn = state_turn(flow.flow, state)
    if not guidelines:
        # Basistests deklarieren ausdrücklich keinen Leitlinienblock.
        turn = replace(
            turn,
            context=tuple(n for n in turn.context if n != "guidelines"),
        )
    return hand_over(flow.flow, turn, subject, _repo(base_max_chars))


def _detail_limit(flow: Flow, state: str) -> int | None:
    """Wie ``ReviewOps.subject``: die Grenze von detail nur im
    Review-Zustand."""
    if flow.state(state).kind != "review":
        return None
    return review_detail_limit(flow, state)


def render_relayed(
    issue: BeadInput, state: str, *args, **kwargs
) -> str:
    """Wie :func:`render_handoff`, die Übergabe überbringt ein Bote
    (Adapter manual)."""
    return render_handoff(issue, state, *args, relay=True, **kwargs)


def render_base_handoff(
    issue: BeadInput,
    state: str,
    *,
    reading_hint: str | None = None,
    max_chars: int | None = None,
    guards: frozenset[str] = frozenset(),
    relay: bool,
) -> str:
    """Nur die Basis: ohne Leitlinien und ohne Bericht. Sie zeigt die
    Modellstufe des Beads nicht; ein Prüfstand ohne eigene erhält die
    erste Stufe des Ablaufs."""
    tiers = phase_flow(state).flow.model_tiers
    if tiers and issue.model_tier is None:
        issue = replace(issue, model_tier=tiers[0])
    return render_handoff(
        issue,
        state,
        base_max_chars=max_chars,
        reading_hint=reading_hint,
        guards=guards,
        relay=relay,
    )


def render_review_handoff(
    issue: BeadInput,
    report: PreflightReport,
    guidelines: Sequence[GuidelineSection] = (),
    *,
    relay: bool,
) -> str:
    return render_handoff(
        issue,
        "implement.review",
        guidelines=guidelines,
        report=report,
        relay=relay,
    )


def render_review_turn(
    issue: BeadInput,
    phase: str,
    report: PreflightReport | None,
    feedback: str | None,
    *,
    pass_allowed: bool,
) -> str:
    """Folgenachricht an das Review nach einer Korrektur."""
    flow = phase_flow(phase)
    subject = TurnInput(
        issue,
        flow.flow,
        f"{phase}.review",
        relay=True, subagents_locked=False,
        sources=verbatim_sources(issue, TRANSCRIPTS),
        report=report,
        feedback=feedback,
        pass_allowed=pass_allowed,
        review_detail_limit=_detail_limit(flow.flow, f"{phase}.review"),
    )
    turn = turn_after(flow, f"{phase}.correction", "done")
    return hand_over(flow.flow, turn, subject)


def render_repair_turn(
    issue: BeadInput,
    finding: str,
    limit: int,
    feedback: str | None,
    base_max_chars: int | None = None,
    source: str = "implement.preflight",
) -> str:
    """Reparaturnachricht an den Umsetzer nach rotem Vorlauf
    (``source``: ``implement.preflight`` oder
    ``implement.final_checks``); ``base_max_chars`` wie bei
    :func:`hand_over`."""
    flow = load_review_flow("implement")
    subject = TurnInput(
        issue,
        flow.flow,
        "implement.correction",
        relay=True, subagents_locked=False,
        finding=finding,
        feedback=feedback,
        feedback_limit=limit,
    )
    turn = turn_after(flow, source, "checks_failed")
    return hand_over(flow.flow, turn, subject, _repo(base_max_chars))


def project_turn(
    name: str,
    state: str,
    answers: Sequence[tuple[str, str]] = (),
    *,
    bead: str = "x-1",
    preflight: PreflightRequest = NO_PREFLIGHT_OPTIONS,
) -> Output:
    """Ablauf und Leitlinien laden, dann die Projektion aufrufen."""
    path = find_flow(name, Path.cwd(), os.environ)
    flow = load_flow_file(path)
    return step_output(
        Request(bead, state, answers, preflight),
        flow, load_package_ops(flow),
        guideline_choice(flow, BeadInput()),
    )


def handoff_of(state: str) -> Output:
    """Übergabe eines Zustands ohne Antwort."""
    return project_turn(flow_name(state), state)


def write_done(
    phase: str, *, preflight: PreflightRequest = NO_PREFLIGHT_OPTIONS
) -> Output:
    """Die Schreibantwort an die Projektion geben."""
    return project_turn(
        flow_name(phase), phase, ((phase, "{}"),), preflight=preflight,
    )


def _repo(base_max_chars: int | None) -> BaseLimit | None:
    """Grenze des Repos für ``hand_over`` (``None``: ungeprüft)."""
    if base_max_chars is None:
        return None
    return BaseLimit(base_max_chars, REPO_ORIGIN)
