"""Step-Übergaben ohne Zugriff auf eine Entwicklerdatenbank."""

import json
import shutil
from pathlib import Path

import pytest

from ki_dev.deltas import beads_changes
from ki_dev.deltas.command import CommandOutput
from tests.handoff_fixtures import (
    FULL,
    SMOKE_CHECKS,
    _preflight_project,
)
from tests.handoff_fixtures import (
    bd as bd,
)
from tests.turn_helpers import handoff_of, project_turn

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def clone_project(bd, tmp_path, monkeypatch):
    _preflight_project(tmp_path, checks=SMOKE_CHECKS)
    target = tmp_path / ".beads"
    target.mkdir(mode=0o700)
    for name in ("metadata.json", "config.yaml", ".gitignore"):
        shutil.copyfile(REPO / ".beads" / name, target / name)
    monkeypatch.setenv("BEADS_DIR", str(target))
    return tmp_path


@pytest.fixture
def beads_ref_double(clone_project, monkeypatch):
    calls = []

    def run(argv):
        if argv == ["bd", "-C", str(clone_project), "where", "--json"]:
            store = json.dumps({"path": str(clone_project / ".beads")})
            return CommandOutput(tuple(argv), 0, store, "")
        assert argv == [
            "bd", "-C", str(clone_project), "vc", "status", "--json",
        ]
        calls.append(argv)
        return CommandOutput(tuple(argv), 0, '{"commit":"base"}', "")

    monkeypatch.setattr(beads_changes, "run_command", run)
    return calls


def test_plain_handoff_without_database(
    clone_project, beads_ref_double,
):
    result = handoff_of("implement")
    assert result.exit_code == 0, result.text
    assert result.text.startswith("Schritt: implement\n")
    assert "Bead: x-1 - Titel [red]rot[/red]\n" in result.text
    assert "\x1b" not in result.text
    assert "GEHEIME" not in result.text
    assert len(beads_ref_double) == 1


def test_build_without_metadata(clone_project, beads_ref_double, bd):
    bd.state["stdout"] = json.dumps([
        {key: value for key, value in FULL.items() if key != "metadata"}
    ])
    result = handoff_of("implement")
    assert result.exit_code == 0, result.text
    assert len(beads_ref_double) == 1


@pytest.mark.parametrize("correction", [False, True])
def test_blocked_without_database(
    clone_project, beads_ref_double, correction,
):
    state = "implement.correction" if correction else "implement"
    result = project_turn(
        "implement",
        state,
        (
            (
                state,
                json.dumps(
                    {
                        "event": "blocked",
                        "feedback": "Voraussetzung fehlt",
                    }
                ),
            ),
        ),
    )
    assert result.exit_code == 0, result.text
    assert "Empfänger: Mensch" in result.text
    assert "Voraussetzung fehlt" in result.text
    assert "implement.blocked" in result.text
    assert "accept" in result.text and "correct" in result.text
    assert len(beads_ref_double) == 1
