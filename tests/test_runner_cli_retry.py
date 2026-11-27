"""resume ohne --answer nach belegtem Ausfall vor dem Turn (CLI).

Echter ClaudeCliAdapter, CallLedger und RunStore; nur der Prozess ist
lokal ersetzt, ohne Modellanfrage.
"""

import json

import pytest

from ki_dev.adapter.executors import ClaudeCliAdapter, Effort
from ki_dev.adapter.executors.contract import (
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests.agent_session_factory import agent_session
from tests.executor_specs import spec_for
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project_fixture

PIN = ClaudeCliAdapter.cli_version_pin


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


class FakeProcess:
    """Versionsprobe und Turn nach Plan; zählt jeden Aufruf."""

    def __init__(self, probe_ok: bool):
        self.probe_ok = probe_ok
        self.calls: list[str] = []

    def __call__(self, argv, *, stdin, timeout_s, cwd, env):
        del stdin, cwd, env
        if argv[-1] == "--version":
            self.calls.append("probe")
            if self.probe_ok:
                return TurnResult(
                    TurnStatus.OK, 0, f"{PIN} (Claude Code)\n", "",
                    tuple(argv), 0.1,
                )
            return TurnResult(
                TurnStatus.TIMEOUT, None, "", "", tuple(argv),
                timeout_s, error="Zeitgrenze",
            )
        self.calls.append("turn")
        return TurnResult(
            TurnStatus.START_ERROR, None, "", "", tuple(argv), 0.0,
            error="Programm nicht startbar",
        )


def real_worker(monkeypatch, tmp_path, process):
    factory = cli.executors

    def executors(*args, **kwargs):
        agents = factory(*args, **kwargs)
        adapter = ClaudeCliAdapter(
            executable="claude", runner=process,
            quota_dir=tmp_path / "quota",
        )
        adapter.measure_quota = lambda _session: QuotaMeasurement(
            QuotaStatus.MEASURED, used_percent=0.0,
            resets_at=9_999_999_999,
        )
        agents["worker"] = agent_session(
            adapter, None, "model", Effort.LOW, spec=spec_for(adapter),
        )
        return agents

    monkeypatch.setattr(cli, "executors", executors)


def halted(tmp_path, project, monkeypatch, *, probe_ok):
    process = FakeProcess(probe_ok)
    real_worker(monkeypatch, tmp_path, process)
    path = profile(tmp_path, project)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "r7")
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "paused_interactive"
    return process, path


def results(store):
    return sorted(
        (store.run_dir / "calls").glob("*-result.json"),
        key=lambda path: path.stat().st_mtime_ns,
    )


@pytest.mark.parametrize(("probe_ok", "turns"), [(False, 0), (True, 1)])
def test_resume_without_answer_retries_operation_once(
    tmp_path, project, monkeypatch, probe_ok, turns,
):
    process, _ = halted(
        tmp_path, project, monkeypatch, probe_ok=probe_ok,
    )
    store = RunStore(tmp_path / "runs", "r7")
    (first,) = results(store)
    assert json.loads(first.read_text())["started"] is False
    pending = store.load_record()["pending"]
    status = json.loads(invoke(tmp_path, "status", "r7").stdout)
    assert status["next"] == "ki-dev -f implement resume r7"
    note = sorted((store.run_dir / "handoffs").glob("*.json"))[-1]
    assert json.loads(note.read_text())["next"] == status["next"]

    resumed = invoke(tmp_path, "resume", "r7")

    assert resumed.exit_code == 0, resumed.output
    # Erneuter Ausfall: wieder Halt vor dem Turn, kein weiterer Versuch.
    assert json.loads(resumed.stdout)["status"] == "paused_interactive"
    assert process.calls == ["probe", *["turn"] * turns] * 2
    events = [row["event"] for row in store.load_events()]
    assert events.count("retry_authorized") == 1
    starts = list((store.run_dir / "calls").glob("*-start.json"))
    assert len(starts) == 2
    assert {
        json.loads(path.read_text())["operation"] for path in starts
    } == {pending["id"]}
    again = store.load_record()["pending"]
    assert again["id"] == pending["id"]
    assert again["call_id"] != pending["call_id"]
    assert store.load_artifact(pending["id"]) is None
    assert all(
        json.loads(path.read_text())["started"] is False
        for path in results(store)
    )


def test_resume_without_answer_accepts_profile(
    tmp_path, project, monkeypatch,
):
    process, path = halted(
        tmp_path, project, monkeypatch, probe_ok=False,
    )

    resumed = invoke(tmp_path, "resume", "r7", "--profile", str(path))

    assert resumed.exit_code == 0, resumed.output
    assert process.calls == ["probe", "probe"]


def test_changed_evidence_under_lock_stops_without_retry(
    tmp_path, project, monkeypatch,
):
    process, _ = halted(tmp_path, project, monkeypatch, probe_ok=False)
    store = RunStore(tmp_path / "runs", "r7")
    call_id = store.load_record()["pending"]["call_id"]
    factory = cli._runner

    def build(*args, **kwargs):
        # Nach der ersten Prüfung, vor der Schreibsperre.
        usage = store.run_dir / "usage" / call_id
        usage.mkdir(parents=True)
        (usage / "000001.json").write_text("{}")
        return factory(*args, **kwargs)

    monkeypatch.setattr(cli, "_runner", build)
    resumed = invoke(tmp_path, "resume", "r7")

    assert resumed.exit_code != 0
    assert "Laufdaten inzwischen verändert" in resumed.output
    assert process.calls == ["probe"]
    assert "retry_authorized" not in [
        row["event"] for row in store.load_events()
    ]
