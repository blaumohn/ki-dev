"""Step-Übergaben ohne Zugriff auf eine Entwicklerdatenbank."""

import json
import shutil
from pathlib import Path

import pytest

from ki_dev.deltas import beads_changes
from ki_dev.deltas.command import CommandOutput, DeltaCommandError
from tests.step_cli_fixtures import (
    FULL,
    _preflight_project,
)
from tests.step_cli_fixtures import (
    bd as bd,
)
from tests.turn_helpers import flow_step, handoff_of

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def clone_project(bd, tmp_path, monkeypatch):
    _preflight_project(tmp_path, checks="[]")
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
    assert result.exit_code == 0, result.stderr
    assert result.stdout.startswith("Schritt: implement\n")
    assert "Bead: x-1 - Titel [red]rot[/red]\n" in result.stdout
    assert "\x1b" not in result.stdout
    assert "GEHEIME" not in result.stdout
    assert result.stderr == ""
    assert len(beads_ref_double) == 1


def test_build_without_metadata(clone_project, beads_ref_double, bd):
    bd.state["stdout"] = json.dumps([
        {key: value for key, value in FULL.items() if key != "metadata"}
    ])
    result = handoff_of("implement")
    assert result.exit_code == 0, result.stderr
    assert len(beads_ref_double) == 1


def test_long_line_without_database(
    clone_project, beads_ref_double, bd,
):
    bd.state["stdout"] = json.dumps([FULL | {"title": "T" * 300}])
    result = handoff_of("implement", terminal_width=40)
    assert result.exit_code == 0, result.stderr
    assert f"Bead: x-1 - {'T' * 300}\n" in result.stdout
    assert len(beads_ref_double) == 1


@pytest.mark.parametrize("correction", [False, True])
def test_blocked_without_database(
    clone_project, beads_ref_double, correction,
):
    state = "implement.correction" if correction else "implement"
    result = flow_step(
        "implement", "x-1", state, f"{state}=-",
        input=json.dumps({
            "event": "blocked", "feedback": "Voraussetzung fehlt",
        }),
    )
    assert result.exit_code == 0, result.stderr
    assert "Empfänger: Mensch" in result.stdout
    assert "Voraussetzung fehlt" in result.stdout
    assert "implement.blocked" in result.stdout
    assert "accept" in result.stdout and "correct" in result.stdout
    assert len(beads_ref_double) == 1


def test_required_beads_ref_without_database_is_cli_error(
    clone_project,
):
    result = handoff_of("implement")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "bd init" in result.stderr
    assert "Traceback" not in result.stderr
    assert isinstance(result.exception, SystemExit)
    assert not (clone_project / ".beads/dolt").exists()


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_delta_process_output_is_not_printed(
    clone_project, monkeypatch, stream,
):
    secret = "FREMDE ROHMELDUNG\nvertraulicher Prozessinhalt"

    def run(argv):
        return CommandOutput(
            tuple(argv), 1,
            secret if stream == "stdout" else "",
            secret if stream == "stderr" else "",
        )

    monkeypatch.setattr(beads_changes, "run_command", run)
    result = handoff_of("implement")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == (
        "Git-/Beads-Referenzen konnten nicht erfasst werden. "
        "Git- und Beads-Zugriff prüfen; eine fehlende "
        "Beads-Datenbank mit bd init anlegen.\n"
    )
    assert secret not in result.output
    assert isinstance(result.exception, SystemExit)


def test_delta_start_error_is_not_printed(clone_project, monkeypatch):
    def run(_argv):
        raise DeltaCommandError("Prozessstart fehlgeschlagen: GEHEIM")

    monkeypatch.setattr(beads_changes, "run_command", run)
    result = handoff_of("implement")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Git- und Beads-Zugriff prüfen" in result.stderr
    assert "GEHEIM" not in result.output
    assert isinstance(result.exception, SystemExit)
