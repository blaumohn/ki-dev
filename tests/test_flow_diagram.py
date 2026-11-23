"""Mermaid-Diagramme der Abläufe: aus der Quelle erzeugt, eingebettet
und gegen die Ausgabe geprüft."""

from __future__ import annotations

import copy
from pathlib import Path

from typer.testing import CliRunner

from ki_dev.cli import app
from ki_dev.flow.diagram import (
    diagram_markers,
    render_mermaid,
    sync_diagrams,
)
from ki_dev.flow.model import HISTORY, load_flow, parse_flow
from ki_dev.flow.validation import targets

ROOT = Path(__file__).parent.parent
IMPLEMENT = load_flow("implement")
MAP = load_flow("map")


def test_every_transition_is_an_edge_with_its_label():
    text = render_mermaid(MAP)
    for t in MAP.transitions:
        source = t.source.replace(".", "__")
        target = t.target.replace(".", "__")
        assert f"    {source} --> {target}: {t.event}" in text


def test_without_escalations_hides_exactly_the_escalation_edges():
    full = render_mermaid(IMPLEMENT).splitlines()
    main = render_mermaid(
        IMPLEMENT, without_escalations=True
    ).splitlines()
    hidden = sum(1 for t in IMPLEMENT.transitions if t.escalation)
    assert hidden > 0
    edges = [
        line for line in full if " --> " in line and "[*]" not in line
    ]
    shown = [
        line for line in main if " --> " in line and "[*]" not in line
    ]
    assert len(edges) - len(shown) == hidden


# Kleinster Ablauf mit History: aus dem Warten zurück in den Zustand,
# aus dem der Lauf kam.
HISTORY_RAW = {
    "name": "pause",
    "vocabulary": {"kinds": ["machine", "wait", "final"]},
    "state": {
        "work": {"kind": "machine", "operation": [{"do": "work"}]},
        "waiting": {"kind": "wait"},
        "finished": {"kind": "final"},
    },
    "statechart": {
        "name": "pause",
        "states": {
            "active": {
                "initial": True,
                "history": {"h": {"type": "shallow"}},
                "transitions": [
                    {"event": "pause", "target": "waiting"}
                ],
                "states": {
                    "work": {
                        "initial": True,
                        "transitions": [
                            {"event": "done", "target": "finished"}
                        ],
                    },
                },
            },
            "waiting": {
                "transitions": [
                    {"event": "resume_requested", "target": "h"}
                ],
            },
            "finished": {"final": True},
        },
    },
}


def test_history_is_a_pseudo_state_not_a_guess():
    """Kein Paketablauf nutzt History; das Format kennt sie (SCXML)."""
    flow = parse_flow(copy.deepcopy(HISTORY_RAW))
    text = render_mermaid(flow)
    assert 'state "@history" as waiting_history' in text
    assert "waiting --> waiting_history: resume_requested" in text
    (back,) = [t for t in flow.transitions if t.target == HISTORY]
    assert targets(flow, back) == {"work"}


def test_output_is_deterministic():
    assert render_mermaid(MAP) == render_mermaid(
        load_flow("map")
    )


def test_guide_diagrams_equal_generated_output():
    for name in ("vertiefung.de.md", "vertiefung.en.md"):
        text = (ROOT / "docs" / name).read_text(encoding="utf-8")
        assert diagram_markers(text) == ["implement", "map"]
        assert sync_diagrams(text, load_flow) == text


def test_cli_prints_the_diagram():
    result = CliRunner().invoke(
        app, ["flow", "show", "implement", "--without-escalations"]
    )
    assert result.exit_code == 0
    assert result.output == render_mermaid(
        IMPLEMENT, without_escalations=True
    )


def test_cli_rejects_unknown_flow_with_exit_2():
    result = CliRunner().invoke(app, ["flow", "show", "nirgends"])
    assert result.exit_code == 2
