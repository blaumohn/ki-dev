"""Durchreichung von ``[preflight] parallel``: Vorlauf und
Schlussvorlauf eines Laufs nutzen den Wert des Profils, die manuelle
Übergabe ohne Profil läuft nacheinander."""

import json
import sys
import threading

import pytest

from ki_dev.ops.checks import preflight
from ki_dev.ops.checks.preflight_config import CommandResult
from tests.handoff_fixtures import (
    _command,
    _preflight_project,
)
from tests.handoff_fixtures import (
    bd as bd,
)
from tests.handoff_fixtures import (
    guideline_sources as guideline_sources,
)
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.turn_helpers import write_done

WAIT_S = 10


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _entry(name, **fields):
    argv = [sys.executable, "-c", "pass"]
    entry = {"name": name, "argv": argv, **fields}
    lines = (f"{k} = {json.dumps(v)}\n" for k, v in entry.items())
    return "[[tests]]\n" + "".join(lines)


class Counting:
    """Ersetzt den Einzelaufruf; zählt gleichzeitig aktive Aufrufe
    unter einem Lock. ``pair`` wartet aufeinander (Barriere je
    Vorlauf), alle übrigen enden sofort."""

    def __init__(self, pair=()):
        self.lock = threading.Lock()
        self.names = []
        self.threads = set()
        self.active = 0
        self.peak = 0
        self.pair = set(pair)
        self.barrier = threading.Barrier(2)

    def __call__(self, _root, spec):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.names.append(spec.name)
            self.threads.add(threading.current_thread())
        try:
            if spec.name in self.pair:
                self.barrier.wait(WAIT_S)
            return CommandResult(
                spec.name, spec.argv, "pass", 0, "ok", False,
                added=spec.added,
            )
        finally:
            with self.lock:
                self.active -= 1


def test_run_preflights_use_parallel_from_profile(
    tmp_path, project, monkeypatch
):
    writing_mock(monkeypatch)
    runner = Counting(pair=("profile-unit", "zwei"))
    monkeypatch.setattr(preflight, "_run_command", runner)
    path = profile(tmp_path, project)
    path.write_text(
        path.read_text() + _entry("zwei")
        + _entry("suite", stage="final")
        + "[preflight]\nparallel = 2\n"
    )
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "r1")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    # Vorlauf (suite zurückgestellt) und Schlussvorlauf: je einmal
    # beide Paarprüfungen gleichzeitig, nie mehr als zwei.
    assert sorted(runner.names) == [
        "profile-unit", "profile-unit", "suite", "zwei", "zwei",
    ]
    assert runner.peak == 2


def test_manual_handoff_runs_checks_one_after_another(
    bd, tmp_path, monkeypatch
):
    _preflight_project(
        tmp_path,
        checks=f"[{_command('a', 'pass')}, {_command('b', 'pass')}]",
    )
    monkeypatch.chdir(tmp_path)
    runner = Counting()
    monkeypatch.setattr(preflight, "_run_command", runner)
    result = write_done("implement")
    assert result.exit_code == 0, result.text
    assert runner.names == ["a", "b"]
    assert runner.threads == {threading.current_thread()}
