"""Halt ``start_failed``: nur ein belegter Agentenausfall vor dem Turn.

Echte run.toml, CallLedger und RunStore; über die CLI nur der Prozess
lokal ersetzt, ohne Modellanfrage.
"""

import json

import pytest

from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.pre_turn import turn_blocker
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_retry import FakeProcess, halted, real_worker
from tests.test_runner_limits import _prepared

ANSWER = '{"event": "done"}'


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _result(status):
    return TurnResult(status, None, "", "", (), 0.0)


PAUSED = "paused_interactive"


@pytest.mark.parametrize(("event", "result", "metered", "halt"), [
    ("agent_failed", TurnStatus.START_ERROR, True, "start_failed"),
    ("agent_failed", TurnStatus.NONZERO_EXIT, True, PAUSED),
    ("agent_failed", None, False, PAUSED),
    ("escalation", TurnStatus.START_ERROR, True, PAUSED),
    ("quota_exhausted", TurnStatus.START_ERROR, True, "stopped"),
    ("turn_failed", TurnStatus.START_ERROR, True, "stopped"),
])
def test_only_proven_agent_failure_halts_in_start_failed(
    tmp_path, event, result, metered, halt,
):
    run = _prepared(tmp_path)
    call_id = None
    if metered:
        call_id = "op-00000042-a"
        ledger = CallLedger(run.store)
        ledger.reserve(call_id, "op-00000042", True, "claude-cli")
        ledger.finish(call_id, _result(result), "x")
    run._send("start", call_id=call_id)

    proven = turn_blocker(run.store, run.model.pending) is None
    run._send(event, reason="x", not_started=proven)

    assert proven is (metered and result is TurnStatus.START_ERROR)
    assert run.status == halt


def _snapshot(store):
    return {
        path: path.read_bytes()
        for name in ("record.json", "events.jsonl", "calls")
        for path in [store.run_dir / name,
                     *(store.run_dir / name).rglob("*")]
        if path.is_file()
    }


def test_answer_with_proven_failure_is_refused_without_writing(
    tmp_path, project, monkeypatch,
):
    process, _ = halted(tmp_path, project, monkeypatch, probe_ok=False)
    store = RunStore(tmp_path / "runs", "r7")
    assert store.record_path.name == "record.json"
    before = _snapshot(store)

    resumed = invoke(tmp_path, "resume", "r7", "--answer", ANSWER)

    assert resumed.exit_code == 2
    assert "Antwort passt nicht zum Laufstatus start_failed" in (
        resumed.output
    )
    assert process.calls == ["probe"]
    assert _snapshot(store) == before


def test_answer_without_proof_is_accepted_in_start_failed(
    tmp_path, project, monkeypatch,
):
    halted(tmp_path, project, monkeypatch, probe_ok=False)
    store = RunStore(tmp_path / "runs", "r7")
    call_id = store.load_record()["pending"]["call_id"]
    result = store.run_dir / "calls" / f"{call_id}-result.json"
    result.write_text(json.dumps(
        {**json.loads(result.read_text()), "started": True}
    ))

    resumed = invoke(tmp_path, "resume", "r7", "--answer", ANSWER)

    assert resumed.exit_code == 0, resumed.output
    # Freigegeben; den begonnenen Aufruf ohne Messung hält danach die
    # Verbrauchsgrenze an.
    assert store.load_record()["data"]["feedback"] == ANSWER
    events = [row["event"] for row in store.load_events()]
    assert events.count("retry_authorized") == 1


@pytest.mark.parametrize("option", [
    ("--abandon-interrupted",), ("--reconcile-result", "result.json"),
])
def test_reconcile_options_are_refused_in_start_failed(
    tmp_path, project, monkeypatch, option,
):
    process, _ = halted(tmp_path, project, monkeypatch, probe_ok=False)
    (tmp_path / "result.json").write_text("{}")
    store = RunStore(tmp_path / "runs", "r7")
    before = _snapshot(store)

    resumed = invoke(tmp_path, "resume", "r7", *option)

    assert resumed.exit_code != 0
    assert "Lauf wartet nicht auf einen Abgleich" in resumed.output
    assert process.calls == ["probe"]
    assert _snapshot(store) == before


def _as_legacy(store):
    """Altlauf: derselbe Halt, wie er vor start_failed gespeichert
    wurde (paused_interactive nach agent_failed)."""
    record = json.loads(store.record_path.read_text())
    record["status"] = "paused_interactive"
    record["machine"]["state"] = [
        "paused_interactive" if name == "start_failed" else name
        for name in record["machine"]["state"]
    ]
    store.record_path.write_text(json.dumps(record))
    path = store.run_dir / "events.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for row in rows:
        if row["target"] == "start_failed":
            row["target"] = "paused_interactive"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def test_legacy_pause_with_proven_failure_retries_once(
    tmp_path, project, monkeypatch,
):
    process, _ = halted(tmp_path, project, monkeypatch, probe_ok=False)
    store = RunStore(tmp_path / "runs", "r7")
    _as_legacy(store)
    status = json.loads(invoke(tmp_path, "status", "r7").stdout)
    assert status["status"] == "paused_interactive"
    assert status["next"] == "ki-dev -f implement resume r7"

    resumed = invoke(tmp_path, "resume", "r7")

    assert resumed.exit_code == 0, resumed.output
    assert json.loads(resumed.stdout)["status"] == "start_failed"
    assert process.calls == ["probe", "probe"]
    events = [row["event"] for row in store.load_events()]
    assert events.count("retry_authorized") == 1


class StartedFailure(FakeProcess):
    """Probe gelingt, der Turn beginnt und endet mit Exitcode 1."""

    def __call__(self, argv, *, stdin, timeout_s, cwd, env):
        if argv[-1] == "--version":
            return super().__call__(
                argv, stdin=stdin, timeout_s=timeout_s, cwd=cwd,
                env=env,
            )
        self.calls.append("turn")
        return TurnResult(
            TurnStatus.NONZERO_EXIT, 1, "", "", tuple(argv), 1.0,
            error="Agentenfehler",
        )


def test_started_turn_failure_pauses_and_requires_answer(
    tmp_path, project, monkeypatch,
):
    process = StartedFailure(probe_ok=True)
    real_worker(monkeypatch, tmp_path, process)
    path = profile(tmp_path, project)
    started = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                     "--run-id", "r7")
    assert json.loads(started.stdout)["status"] == "paused_interactive"

    resumed = invoke(tmp_path, "resume", "r7")

    assert resumed.exit_code == 2
    assert "Lauf wartet auf eine Antwort: --answer" in resumed.output
    assert process.calls == ["probe", "turn"]
