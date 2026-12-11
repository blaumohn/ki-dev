"""Auswahl der Leitlinien-Einträge je Turn aus den Repo-Quellen."""

from pathlib import Path

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.ops.context.guidelines import (
    render_guideline_block,
    select_guidelines,
)
from ki_dev.ops.context.guidelines_source import load_guidelines
from ki_dev.runner.turns import declared_turns
from tests.guideline_fixtures import SOURCES

REPO = Path(__file__).resolve().parents[1]
FLOWS = ("map", "investigate", "graph", "materialize", "implement")

_PLANNING = (
    (
        "architektur-planung", "fallbacks", "datenregeln",
        "ueberschaubarkeit", "modulgrenzen", "eine-quelle",
        "module-mit-nutzer", "tests-fehlerpfade", "tests-sicherheit",
    ),
    (
        "sprache", "validierung", "validierung-beziehungen",
        "prozesse", "ablaeufe", "ausnahmen",
    ),
    (
        "beads-lesen", "rollenrechte", "auftrag-stand",
        "beads-zugriff", "quellenverweise", "kriterienform",
    ),
)
_IMPLEMENT = (
    (
        "programmierung-umsetzung", "docstrings-kopf", "docstrings",
        "funktionen-eine-aufgabe", "programmfluss", "fallbacks",
        "datenregeln", "fehlerbehandlung", "ueberschaubarkeit",
        "modulgrenzen", "eine-quelle", "module-mit-nutzer",
        "ressourcen", "tests-fehlerpfade", "tests-sicherheit",
    ),
    (
        "einleitung", "sprache", "validierung",
        "validierung-beziehungen", "prozesse", "ablaeufe",
        "ausnahmen",
    ),
    (
        "beads-lesen", "rollenrechte", "auftrag-stand",
        "beads-zugriff", "python-pytest", "sitzungsende",
    ),
)
_NEUTRAL = (
    (),
    (),
    (
        "beads-lesen", "quellenverweise", "rollenrechte",
        "auftrag-stand", "ergebnis-ausserhalb", "beads-zugriff",
        "notes-ausserhalb", "kommentar-journal", "kriterienform",
        "sitzungsende",
    ),
)
_EXPECTED = {
    "map": _NEUTRAL,
    "investigate": _NEUTRAL,
    "graph": _PLANNING,
    "materialize": _PLANNING,
    "implement": _IMPLEMENT,
}
# Turns, die über ihren Ablauf hinaus Einträge erhalten.
_EXTRA = {"materialize.review": ((), ("wirkorte",), ())}


def _turn_keys(phase):
    keys = {t.key for t in declared_turns(load_flow(phase))}
    return sorted(keys - {None})


def _guideline_turn_keys(phase):
    """Turns mit Leitlinien im Kontext (Regel von guideline_choice)."""
    keys = {
        t.key
        for t in declared_turns(load_flow(phase))
        if "guidelines" in t.context
    }
    return sorted(keys - {None})


def _selected_ids(turn):
    selected = select_guidelines(load_guidelines(REPO), turn)
    return tuple(
        sorted(s.id for s in selected if s.source == str(source.path))
        for source in SOURCES
    )


@pytest.mark.parametrize(
    ("phase", "turn"),
    [(p, t) for p in _EXPECTED for t in _guideline_turn_keys(p)],
)
def test_turn_selects_exactly_its_entries(phase, turn):
    assert turn.startswith(f"{phase}.")
    extra = _EXTRA.get(turn, ((),) * len(SOURCES))
    assert _selected_ids(turn) == tuple(
        sorted((*ids, *more))
        for ids, more in zip(_EXPECTED[phase], extra, strict=True)
    )


def test_every_phase_declares_write_review_and_again():
    for name in ("graph", "materialize", "implement"):
        assert _turn_keys(name) == sorted(
            f"{phase}.{turn}"
            for phase in load_flow(name).phases
            for turn in ("again", "correction", "review", "write")
        )


def test_examples_and_unassigned_entries_reach_no_planning_turn():
    reached = {
        s.id
        for phase in ("graph", "materialize", "implement")
        for turn in _turn_keys(phase)
        for s in select_guidelines(load_guidelines(REPO), turn)
    }
    assert not [sid for sid in reached if "-beispiel-" in sid]
    assert not reached & {
        "ergebnis-ausserhalb", "notes-ausserhalb", "kommentar-journal",
        "python-ausserhalb", "leitlinien-pflege",
        "leitlinien-uebergabe", "leitlinien-quellen",
        "ausnahmen-bestand", "verbrauchsmessung", "geltungsbereich",
        "automatisierte-pruefung", "gemeinsame-regeln",
        "dokumentation-im-code",
    }


@pytest.mark.parametrize(
    ("phase", "turn"),
    [(p, t) for p in FLOWS for t in _guideline_turn_keys(p)],
)
def test_block_has_no_page_markup(phase, turn):
    selected = select_guidelines(load_guidelines(REPO), turn)
    block = render_guideline_block(selected)
    assert block
    assert not [
        line for line in block.splitlines()
        if line.lstrip().startswith("{:")
    ]
