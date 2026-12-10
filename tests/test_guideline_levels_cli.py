"""Leitlinienauswahl im Bead über die CLI: Start, Fortsetzen und Halt
im Lauf (ki-dev-ablauf-2bgu.11). Gemeinsame Helfer in
test_guideline_levels."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from ki_dev.flow.model import load_flow
from ki_dev.ops.context.beads_reader import read_issue
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runner.history import status_document
from tests.guideline_fixtures import write_guidelines
from tests.test_beads_reader import _install_graph, _node
from tests.test_guideline_level_reader import _chosen
from tests.test_guideline_levels import (
    ISSUE,
    SOURCE,
    _issue,
    _level,
    _render,
    _without_guidelines,
)
from tests.test_runner_cli_package import (
    invoke,
    profile,
    project,
    writing_mock,
)

__all__ = ["project"]


# --- CLI: Start, Fortsetzen, Halt im Lauf ----------------------------


def _bead(monkeypatch, *levels):
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: _issue(*levels)
    )


def test_start_rejects_unknown_id_before_prepare_run(
    tmp_path, project, monkeypatch
):
    _bead(monkeypatch, _level("x-1", add=["nein"]))
    monkeypatch.setattr(
        cli, "prepare_run",
        lambda *_: pytest.fail("prepare_run vor der Prüfung"),
    )
    path = profile(tmp_path, project)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert "Bead x-1" in result.output
    assert f"[{SOURCE}].add[0]" in result.output.replace("\n", "")
    assert "Q0" not in result.output
    assert not (tmp_path / "runs").exists()


def test_start_names_the_parent_bead(tmp_path, project, monkeypatch):
    _bead(
        monkeypatch,
        _level("x-0", add=["common"], source="fremd.yaml"),
        _level("x-1"),
    )
    path = profile(tmp_path, project)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert "Bead x-0" in result.output
    assert not (tmp_path / "runs").exists()


def _halting_profile(tmp_path, project):
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        'executor = "mock"', 'executor = "inbox"', 1,
    ).replace("answers = ['{}', '{}']\n", ""))
    return path


def test_resume_rejects_unknown_id_and_keeps_the_run(
    tmp_path, project, monkeypatch
):
    path = _halting_profile(tmp_path, project)
    _bead(monkeypatch)
    started = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "r-1",
    )
    assert started.exit_code == 0, started.output
    store = RunStore(tmp_path / "runs", "r-1")
    before = status_document(store)
    files = sorted(p.name for p in store.run_dir.iterdir())

    _bead(monkeypatch, _level("x-1", add=["nein"]))
    result = invoke(tmp_path, "resume", "r-1")

    assert result.exit_code == 2, result.output
    assert "Bead x-1" in result.output
    assert ".add[0]" in result.output.replace("\n", "")
    assert status_document(store) == before
    assert sorted(p.name for p in store.run_dir.iterdir()) == files


def test_invalid_choice_during_the_run_halts_with_exit_2(
    tmp_path, project, monkeypatch
):
    path = profile(tmp_path, project)
    valid = _issue()
    broken = _issue(_level("x-1", add=["nein"]))
    reads = []

    def read(*_):
        reads.append(1)
        return valid if len(reads) == 1 else broken

    monkeypatch.setattr(cli, "read_issue", read)
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "r-halt",
    )
    assert result.exit_code == 2, result.output
    assert len(reads) >= 2
    assert ".add[0]" in result.output.replace("\n", "")
    status = status_document(RunStore(tmp_path / "runs", "r-halt"))
    assert status["status"] != "finished"


def _invoke_flow(tmp_path, flow, *args):
    return CliRunner().invoke(
        cli.commands(flow, tmp_path / "flow.toml"),
        [*args, "--runs-dir", str(tmp_path / "runs")],
    )


def test_flow_without_guided_turn_starts_without_guidelines(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    _bead(monkeypatch, _level("x-1", add=["nein"], source="fremd.yaml"))
    path = profile(tmp_path, project)
    flow = _without_guidelines(load_flow("implement"))
    result = _invoke_flow(
        tmp_path, flow, "start", "x-1", "--profile", str(path)
    )
    assert result.exit_code == 0, result.output
    assert calls
    assert all("Q0:" not in call.prompt for call in calls)


def test_same_flow_with_a_guided_turn_rejects_the_start(
    tmp_path, project, monkeypatch
):
    _bead(monkeypatch, _level("x-1", add=["nein"], source="fremd.yaml"))
    path = profile(tmp_path, project)
    result = _invoke_flow(
        tmp_path, load_flow("implement"),
        "start", "x-1", "--profile", str(path),
    )
    assert result.exit_code == 2, result.output
    flat = result.output.replace("\n", "")
    assert "Bead x-1" in flat
    assert "metadata.handoff.guidelines[fremd.yaml]" in flat
    assert not (tmp_path / "runs").exists()


def test_choice_of_a_non_epic_parent_reaches_the_handoff(
    tmp_path, monkeypatch
):
    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    own = {
        key: ISSUE[key]
        for key in ("design", "acceptance_criteria")
    }
    graph = {
        "x-1": {**_node("x-1", "middle"), **own, "metadata": {
            "handoff": {"source_refs": ISSUE["source_refs"]},
        }},
        "middle": _chosen(
            _node("middle", context="M"),
            {SOURCE: {"add": ["map-task"]}},
        ),
    }
    _install_graph(monkeypatch, tmp_path, graph)
    issue = read_issue("x-1", tmp_path)
    _, text = _render(issue)
    assert "Q0:map-task" in text
