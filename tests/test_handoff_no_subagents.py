"""Jede Übergabe an einen Agenten verbietet Unter-Agenten.

Der Wortlaut steht einmal in ``turns/no-subagents.txt``; jede
Agentenvorlage bindet ihn als eigene Zeile direkt unter der Bead-Zeile
ein. Übergaben an den Menschen (erste Zeile „Empfänger: Mensch“)
erhalten ihn nicht.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.flow.templates import SHIPPED, text
from ki_dev.handoff import projection
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.runner.turns import declared_turns
from tests.test_investigate_flow import write_guidelines
from tests.turn_helpers import project_turn

LINE = "Starte keine Unter-Agenten."
PLACEHOLDER = "${no_subagents}"
TEMPLATE_BEAD = "Bead: ${bead}"
HUMAN = "Empfänger: Mensch"
FLOWS = ("map", "graph", "materialize", "implement", "investigate")
"""Mitgelieferte Abläufe."""

GOLDEN = Path(__file__).parent / "golden"
GOLDEN_FILES = sorted(
    [
        *(GOLDEN / "handoff").glob("*.txt"),
        *(GOLDEN / "runner").glob("*.txt"),
    ]
)
STDOUT = "--- stdout ---"


def _handoff_lines(path: Path) -> list[str]:
    """Übergabezeilen einer Golden-Datei; Projektionsdateien beginnen
    mit Exitcode und ``--- stdout ---``."""
    lines = path.read_text(encoding="utf-8").split("\n")
    if STDOUT in lines:
        return lines[lines.index(STDOUT) + 1 :]
    return lines


def _placement_error(
    lines: list[str], line: str, bead: str
) -> str | None:
    """Abweichung von „genau einmal, direkt unter der Bead-Zeile“."""
    count = lines.count(line)
    if count == 0:
        return "fehlt"
    if count > 1:
        return f"Anzahl {count} statt 1"
    position = lines.index(line)
    if position == 0 or lines[position - 1] != bead:
        return f"Lage: Zeile {position + 1} nicht direkt unter „{bead}“"
    return None


def _goes_to_human(lines: list[str]) -> bool:
    return lines[0] == HUMAN


def _bead_line(lines: list[str]) -> str:
    (bead,) = [line for line in lines if line.startswith("Bead: ")]
    return bead


def _template_errors(flow_names: tuple[str, ...]) -> list[str]:
    """Abweichungen aller Agentenvorlagen, je mit Ablauf und Vorlage."""
    errors = []
    for name in flow_names:
        flow = load_flow(name)
        templates = sorted({t.template for t in declared_turns(flow)})
        for template in templates:
            source = text(flow.templates, template, flow.root)
            lines = source.split("\n")
            if _goes_to_human(lines):
                continue
            error = _placement_error(lines, PLACEHOLDER, TEMPLATE_BEAD)
            if error:
                errors.append(f"{name}: {template}: {error}")
    return errors


# --- Golden-Übergaben -------------------------------------------------


def test_goldens_exist():
    assert len(GOLDEN_FILES) >= 20


@pytest.mark.parametrize("path", GOLDEN_FILES, ids=lambda p: p.name)
def test_golden_agent_handoff_forbids_subagents_once(path):
    lines = _handoff_lines(path)
    if _goes_to_human(lines):
        assert LINE not in lines, path.name
        return
    error = _placement_error(lines, LINE, _bead_line(lines))
    assert error is None, f"{path.name}: {error}"


def test_human_goldens_are_covered():
    """Beide Arten kommen in den Golden-Dateien vor."""
    human = [
        p for p in GOLDEN_FILES if _goes_to_human(_handoff_lines(p))
    ]
    assert human and len(human) < len(GOLDEN_FILES)


# --- Vorlagen der Abläufe ---------------------------------------------


def test_every_agent_template_of_shipped_flows_has_the_placeholder():
    assert _template_errors(FLOWS) == []


def test_shipped_flows_declare_agent_and_human_templates():
    templates = {
        t.template
        for name in FLOWS
        for t in declared_turns(load_flow(name))
    }
    agents = {"write-again", "again-graph", "again-materialize"}
    assert agents <= templates
    assert {"write-decision", "decision-other"} <= templates


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (["Schritt: x", TEMPLATE_BEAD, "", "Text"], "fehlt"),
        (
            ["Schritt: x", TEMPLATE_BEAD, "", PLACEHOLDER],
            "Lage: Zeile 4 nicht direkt unter „Bead: ${bead}“",
        ),
        ([PLACEHOLDER, TEMPLATE_BEAD], "Lage: Zeile 1"),
        (
            ["Schritt: x", TEMPLATE_BEAD, PLACEHOLDER, PLACEHOLDER],
            "Anzahl 2 statt 1",
        ),
        (
            ["Schritt: x", TEMPLATE_BEAD + " " + PLACEHOLDER],
            "fehlt",
        ),
    ],
)
def test_placement_error_names_the_deviation(lines, expected):
    error = _placement_error(lines, PLACEHOLDER, TEMPLATE_BEAD)
    assert error is not None and error.startswith(expected)


def test_placement_accepts_own_line_under_bead():
    lines = ["Schritt: x", TEMPLATE_BEAD, PLACEHOLDER, ""]
    assert _placement_error(lines, PLACEHOLDER, TEMPLATE_BEAD) is None


def test_template_errors_name_flow_and_template(monkeypatch):
    """Eine fehlerhafte Agentenvorlage nennt Ablauf, Vorlage und
    Abweichung; die Vorlage an den Menschen bleibt ungeprüft."""
    broken = {
        "role-investigate": "Schritt: investigate\nBead: ${bead}\n",
        "review-investigate": (
            "Schritt: review\n${no_subagents}\nBead: ${bead}\n"
        ),
    }
    original = text.__wrapped__

    def patched(name, template, root=SHIPPED):
        if template in broken:
            return broken[template].removesuffix("\n")
        return original(name, template, root)

    monkeypatch.setattr(
        "tests.test_handoff_no_subagents.text", patched
    )
    errors = _template_errors(("investigate",))
    assert "investigate: role-investigate: fehlt" in errors
    assert any(
        e.startswith("investigate: review-investigate: Lage")
        for e in errors
    )
    assert not any("decision-other" in e for e in errors)


# --- Echte Übergabe von investigate -----------------------------------


@pytest.fixture
def investigation(tmp_path, monkeypatch):
    write_guidelines(tmp_path)
    issue = BeadInput(
        id="x-1",
        title="Untersuchung",
        description="Frage",
        design="Lesen",
        acceptance_criteria="1. Ergebnis mit Fundstelle",
        source_refs=["evidence.txt:1"],
    )
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    monkeypatch.chdir(tmp_path)


@pytest.mark.parametrize(
    ("state", "answers"),
    [
        ("investigate", ()),
        (
            "investigate.review",
            (("investigate", json.dumps({"feedback": "Befund"})),),
        ),
    ],
)
def test_real_investigate_handoffs_forbid_subagents_once(
    investigation, state, answers
):
    result = project_turn("investigate", state, answers)
    assert result.exit_code == 0, result.text
    lines = result.text.split("\n")
    error = _placement_error(lines, LINE, "Bead: x-1 - Untersuchung")
    assert error is None, f"{state}: {error}"


# --- Eine Quelle ------------------------------------------------------


def test_wording_lives_only_in_the_shared_text():
    root = Path(str(SHIPPED.joinpath("templates")))
    holders = sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*.txt")
        if "Unter-Agenten" in path.read_text(encoding="utf-8")
    )
    assert holders == ["turns/no-subagents.txt"]
    assert text("turns", "no-subagents") == LINE
