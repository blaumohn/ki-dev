"""Basisgrenze der Korrekturübergabe: Der Vorlaufbefund (Baustein
``finding``) zählt wie der Prüfbericht nicht zur Basis und bleibt
ungekürzt (bd:98xd)."""

from pathlib import Path

import pytest

from ki_dev.handoff_limit import (
    DEFAULT_BASE_MAX_CHARS,
    HandoffBaseTooLongError,
)
from ki_dev.ops.checks.findings import repair_finding
from ki_dev.ops.checks.preflight_config import (
    CommandResult,
    CommandSpec,
    PreflightConfig,
    PreflightReport,
)
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.feedback import DEFAULT_FEEDBACK_MAX_CHARS
from tests.turn_helpers import render_repair_turn

LIMIT = DEFAULT_BASE_MAX_CHARS
SOURCES = ("implement.preflight", "implement.final_checks")
ARTIFACT = Path("/lauf/preflight/bericht.json")


def _issue(title: str) -> BeadInput:
    return BeadInput(
        id="x-1",
        title=title,
        description="d",
        design="g",
        acceptance_criteria="1. a",
        source_refs=["a.md#L1"],
    )


def _finding(count: int) -> str:
    """Befund aus ``repair_finding`` mit vielen roten Prüfungen."""
    specs = tuple(
        CommandSpec(f"pruefung{index}", ("true",), 10)
        for index in range(count)
    )
    results = tuple(
        CommandResult(
            spec.name, spec.argv, "fail", 1, "Fehler " * 150, False
        )
        for spec in specs
    )
    report = PreflightReport(
        "2026-01-01T00:00:00", results, False, ARTIFACT
    )
    return repair_finding(report, PreflightConfig((), specs))


FINDING = _finding(13)
FEEDBACK = "r" * DEFAULT_FEEDBACK_MAX_CHARS


def test_finding_exceeds_the_limit():
    assert len(FINDING) > LIMIT
    assert f"Vollständig: {ARTIFACT}" in FINDING


@pytest.mark.parametrize("source", SOURCES)
def test_repair_turn_renders_long_finding_complete(source):
    text = render_repair_turn(
        _issue("Titel"), FINDING, DEFAULT_FEEDBACK_MAX_CHARS, None,
        base_max_chars=LIMIT, source=source,
    )
    assert FINDING in text
    assert f"Vollständig: {ARTIFACT}" in text


@pytest.mark.parametrize("source", SOURCES)
def test_base_without_finding_fits_with_full_title_and_feedback(source):
    text = render_repair_turn(
        _issue("T" * 200), "", DEFAULT_FEEDBACK_MAX_CHARS, FEEDBACK,
        base_max_chars=LIMIT, source=source,
    )
    assert "T" * 200 in text
    assert FEEDBACK in text
    assert len(text) < LIMIT


@pytest.mark.parametrize("source", SOURCES)
def test_long_base_is_still_rejected_without_counting_finding(source):
    title = "GEHEIM" * 1000
    with pytest.raises(HandoffBaseTooLongError) as error:
        render_repair_turn(
            _issue(title), FINDING, DEFAULT_FEEDBACK_MAX_CHARS, None,
            base_max_chars=LIMIT, source=source,
        )
    diagnosis = str(error.value)
    without_finding = render_repair_turn(
        _issue(title), "", DEFAULT_FEEDBACK_MAX_CHARS, None,
        source=source,
    )
    assert error.value.actual <= len(without_finding)
    assert ("title", len(title)) in error.value.fields
    assert "GEHEIM" not in diagnosis
    assert "Fehler" not in diagnosis
