"""Aufrufgrenze je Lauf: ohne Profilwert 6 je Phase des Ablaufs, ein
Profilwert gilt für den ganzen Lauf."""

import json
import shlex

import pytest
from typer.testing import CliRunner

from ki_dev.flow.model import load_flow
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.limits import limit_reasons
from ki_dev.runner.package import PackageRunner
from tests.test_flow_cut import _script
from tests.test_flow_map_start import (
    FIX,
    PASS,
    _issue,
    _materialize_profile,
)
from tests.test_flow_map_start import project as project_fixture
from tests.test_flow_two_phases import run_flow
from tests.test_package_runner_halt import _halt_flow
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as package_project

DECISION = {
    "event": "decision", "detail": "Frage", "requirement_ref": None,
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _saved_calls(store) -> int:
    return store.load_record()["limits"]["run"]["max_agent_calls"]


def test_materialize_gets_six_calls_per_phase(tmp_path):
    result, _, _, store = run_flow(
        load_flow("materialize"), tmp_path, _script("PASS")
    )

    assert result["status"] == "finished"
    assert _saved_calls(store) == 12


def test_implement_keeps_six_calls(tmp_path, monkeypatch):
    work = package_project.__wrapped__(tmp_path, monkeypatch)
    path = profile(tmp_path, work)
    path.write_text(
        path.read_text().replace("[limits]\nmax_agent_calls = 6\n", "")
    )

    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "r7",
    )

    assert result.exit_code == 0, result.output
    assert _saved_calls(RunStore(tmp_path / "runs", "r7")) == 6


def test_flow_without_phase_counts_as_one(tmp_path):
    class Turns:
        def measure(self, _handoff):
            return {"role": "test", "context": 85_000}

    flow = _halt_flow()
    assert flow.phases == ()
    store = RunStore(tmp_path, "flat")
    run = PackageRunner(
        flow, BoundOperations({}, {}), store, turns=Turns()
    )

    run.start({"bead_id": "x-1"})

    assert run.phases == 1
    assert _saved_calls(store) == 6


def _materialize(tmp_path, *args):
    result = CliRunner().invoke(
        cli.commands(load_flow("materialize"), tmp_path / "flow.toml"),
        [*args, "--runs-dir", str(tmp_path / "runs")],
    )
    if not isinstance(result.exception, (SystemExit, type(None))):
        raise result.exception
    assert result.exit_code == 0, result.output
    return result.stdout


def _start(tmp_path, project, monkeypatch, reviews, extra=""):
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: _issue(["notizen.md:1"])
    )
    path = _materialize_profile(tmp_path, project, reviews)
    path.write_text(
        path.read_text(encoding="utf-8") + extra, encoding="utf-8"
    )
    document = json.loads(_materialize(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "planung",
    ))
    return path, document


def _store(tmp_path) -> RunStore:
    return RunStore(tmp_path / "runs", "planung")


def test_profile_value_stops_before_the_fifth_call(
    tmp_path, project, monkeypatch,
):
    path, document = _start(
        tmp_path, project, monkeypatch, [FIX, PASS],
        "[limits]\nmax_agent_calls = 4\n",
    )

    assert document["status"] == "stopped"
    assert document["reason"] == (
        "Aufrufgrenze erreicht: 4 "
        "(Profil: limits.run.max_agent_calls = 4)"
    )
    assert document["next_profile"] == shlex.join([
        "ki-dev", "-f", "materialize", "resume", "planung",
        "--profile", str(path.resolve()),
    ])
    assert document["usage"]["calls"] == 4
    assert _saved_calls(_store(tmp_path)) == 4


@pytest.mark.parametrize(
    ("calls", "reasons"),
    [(3, []), (4, [
        "Aufrufgrenze erreicht: 4 "
        "(Profil: limits.run.max_agent_calls = 4)"
    ])],
)
def test_limit_reasons_halt_at_the_profile_value(calls, reasons):
    limits = {"run": {"max_agent_calls": 4}, "role": {}}
    measured = {"role": "r", "calls": calls}

    assert limit_reasons(measured, limits) == reasons


def _resume_with_profile(tmp_path, path) -> list[str]:
    _materialize(tmp_path, "resume", "planung", "--profile", str(path))
    record = _store(tmp_path).load_record()
    return record["data"]["resumptions"][-1]["changes"]


def test_resume_with_same_profile_reports_no_limit_change(
    tmp_path, project, monkeypatch,
):
    path, document = _start(tmp_path, project, monkeypatch, [DECISION])
    assert document["status"] == "awaiting_input"
    assert _saved_calls(_store(tmp_path)) == 12

    assert _resume_with_profile(tmp_path, path) == []
    assert _saved_calls(_store(tmp_path)) == 12


def test_resume_of_old_default_reports_the_new_limit(
    tmp_path, project, monkeypatch,
):
    path, _ = _start(tmp_path, project, monkeypatch, [DECISION])
    store = _store(tmp_path)
    record = store.load_record()
    record["limits"]["run"]["max_agent_calls"] = 6
    store.save_record(record)

    changes = _resume_with_profile(tmp_path, path)

    assert changes == ["limits.run.max_agent_calls 6 → 12"]
    history = _materialize(tmp_path, "history", "planung")
    assert "limits.run.max_agent_calls 6 → 12" in history
