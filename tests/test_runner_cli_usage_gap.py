"""Verbrauchslücke nach beendetem Aufruf: Halt in ``uncertain`` und
Abgleich (ki-dev-ablauf-0yne)."""

import json

import pytest

from ki_dev.adapter.contract import AgentTurnError
from ki_dev.adapter.executors import (
    ExecutorSpec,
    Measure,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.mock import MockAnswers
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner import cli
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.call_records import RecordViolation, load_result
from ki_dev.runner.meter import Meter
from ki_dev.usage_accounting import UPPER_BOUND_NOTE
from tests.test_runner_cli_abandon import CLAUDE, COST, FAKE
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_dispatch_budget import _event
from tests.test_runner_limits import MEASURED, _prepared

UNKNOWN = "Verbrauch eines Agentenaufrufs unbekannt"
TIMEOUT = TurnResult(
    TurnStatus.TIMEOUT, None, "", "", (), 1800.0, error="Zeitgrenze",
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


# --- Lauf über die CLI ------------------------------------------------


def timed_out(tmp_path, project, monkeypatch, spec):
    """Lauf in paused_interactive: Der Aufruf des Prüfers (der zweite)
    läuft ohne Verbrauchsangabe in die Zeitgrenze."""
    original = MockAnswers.ask
    calls = []

    def ask(self, request):
        calls.append(request)
        if len(calls) == 2:
            self.last_result = TIMEOUT
            raise AgentTurnError(TIMEOUT)
        answer = original(self, request)
        self.last_result = TurnResult(
            TurnStatus.OK, 0, answer, "", (), 0.0, usage=COST,
        )
        return answer

    monkeypatch.setattr(MockAnswers, "ask", ask)
    factory = cli.executors

    def booked(*args, **kwargs):
        agents = factory(*args, **kwargs)
        for agent in agents.values():
            agent.spec = spec
        return agents

    monkeypatch.setattr(cli, "executors", booked)
    path = profile(tmp_path, project)
    # Obergrenzen je Rolle verschieden: gebucht wird die des Prüfers.
    path.write_text(path.read_text().replace(
        "[worker]\n", "[worker]\nmax_budget_usd = 0.7\n"
    ).replace(
        "[review]\n", "[review]\nmax_budget_usd = 0.4\n"
    ))
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "r7",
    )
    document = json.loads(result.stdout)
    assert document["status"] == "paused_interactive"
    assert document["state"] == "implement.review"
    return calls, RunStore(tmp_path / "runs", "r7")


def uncertain(tmp_path, project, monkeypatch, spec=CLAUDE):
    """Derselbe Lauf nach der Freigabe des Agentenfehlers."""
    calls, store = timed_out(tmp_path, project, monkeypatch, spec)
    result = invoke(tmp_path, "resume", "r7", "--answer", "weiter")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "uncertain"
    assert len(calls) == 2
    return calls, store


def settlements(store):
    return list((store.run_dir / "calls").glob("*-settlement.json"))


def test_halt_names_gap_and_both_commands(
    tmp_path, project, monkeypatch,
):
    _, store = uncertain(tmp_path, project, monkeypatch)
    document = json.loads(invoke(tmp_path, "status", "r7").stdout)
    assert document["status"] == "uncertain"
    assert UNKNOWN in document["reason"]
    assert document["next"] == (
        "ki-dev -f implement resume r7 --reconcile-result DATEI"
    )
    assert document["next_unchanged"] == (
        "ki-dev -f implement resume r7 --abandon-interrupted"
    )
    assert document["usage"]["unknown_usage_calls"] == [
        store.load_record()["pending"]["call_id"]
    ]


def test_abandon_repeats_call_once_with_upper_bound(
    tmp_path, project, monkeypatch,
):
    calls, store = uncertain(tmp_path, project, monkeypatch)
    call_id = store.load_record()["pending"]["call_id"]

    result = invoke(tmp_path, "resume", "r7", "--abandon-interrupted")

    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "finished"
    assert len(calls) == 3  # Umsetzer, Zeitablauf, Prüfer erneut
    usage = document["usage"]
    assert usage["upper_bound_calls"] == [{
        "call_id": call_id, "cost_usd": 0.4, "note": UPPER_BOUND_NOTE,
    }]
    assert usage["gaps"] == []
    assert "unknown_usage_calls" not in usage
    assert usage["cost_usd"] == pytest.approx(0.6)


def test_reconcile_finishes_without_another_call(
    tmp_path, project, monkeypatch,
):
    calls, store = uncertain(tmp_path, project, monkeypatch)
    answer = tmp_path / "ergebnis.json"
    answer.write_text(json.dumps({
        "event": "PASS", "update": {}, "usage": COST,
    }))

    result = invoke(
        tmp_path, "resume", "r7", "--reconcile-result", str(answer)
    )

    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "finished"
    assert len(calls) == 2
    assert document["usage"]["gaps"] == []
    assert document["usage"]["cost_usd"] == pytest.approx(0.2)


def test_changed_worktree_is_rejected(tmp_path, project, monkeypatch):
    calls, store = uncertain(tmp_path, project, monkeypatch)
    before = store.record_path.read_bytes()
    (project / "neu.txt").write_text("geändert\n")

    result = invoke(tmp_path, "resume", "r7", "--abandon-interrupted")

    assert result.exit_code != 0
    assert "tree" in result.output
    assert store.record_path.read_bytes() == before
    assert store.load_record()["status"] == "uncertain"
    assert settlements(store) == []
    assert len(calls) == 2


def test_other_provider_needs_reconcile(tmp_path, project, monkeypatch):
    calls, store = uncertain(tmp_path, project, monkeypatch, FAKE)

    result = invoke(tmp_path, "resume", "r7", "--abandon-interrupted")

    assert result.exit_code != 0
    assert "Obergrenze unbestimmbar" in result.output
    assert "--reconcile-result" in result.output
    assert store.load_record()["status"] == "uncertain"
    assert settlements(store) == []
    assert len(calls) == 2


# --- Wächter der Lauf-Maschine ----------------------------------------


@pytest.mark.parametrize(("own", "status"), [
    (None, "stopped"), ("op-00000042-b", "stopped"),
    ("op-00000042-a", "uncertain"),
])
def test_only_gap_of_pending_call_is_uncertain(tmp_path, own, status):
    run = _prepared(tmp_path)
    run.model.pending = {**run.model.pending, "call_id": own}
    run._send("measured", measurement={
        **MEASURED, "quota_left": 8.0, "gaps": [UNKNOWN],
        "unknown_usage_calls": ["op-00000042-a"],
    })
    assert run.status == status
    assert UNKNOWN in run.model.halt_reason
    # Weitere erreichte Grenzen stehen mit im Grund.
    assert "Kontingentreserve" in run.model.halt_reason
    assert run.model.pending["id"] == "op-00000042"


# --- Kostenbuch -------------------------------------------------------


def ledger_with_timeout(tmp_path, provider="claude-cli"):
    store = RunStore(tmp_path, "r1")
    store.initialize({"package": "p", "digest": "d"})
    ledger = CallLedger(store)
    ledger.reserve("op-1-a", "op-1", True, provider)
    ledger.finish("op-1-a", TIMEOUT, "Zeitgrenze")
    assert ledger.totals()["unknown_usage_calls"] == ["op-1-a"]
    return store, ledger


def _abandon(ledger, amount):
    ledger.abandon("op-1-a", amount)


def _reconcile(ledger, amount):
    ledger.reconcile(
        "op-1-a", {"usage": {**COST, "cost_usd": amount}}
    )


@pytest.mark.parametrize("settle", [_abandon, _reconcile])
def test_settlement_closes_gap_beside_the_result(tmp_path, settle):
    store, ledger = ledger_with_timeout(tmp_path)
    path = store.run_dir / "calls" / "op-1-a-result.json"
    before = path.read_bytes()

    settle(ledger, 0.4)
    settle(ledger, 0.4)  # Wiederholung ohne Fehler

    totals = ledger.totals()
    assert totals["gaps"] == []
    assert "unknown_usage_calls" not in totals
    assert totals["calls"] == 1
    assert totals["cost_usd"] == pytest.approx(0.4)
    assert path.read_bytes() == before
    settlement, = settlements(store)
    assert load_result(store, "op-1-a") == json.loads(
        settlement.read_text()
    )
    with pytest.raises(RunStoreError):
        settle(ledger, 0.5)
    assert ledger.totals()["cost_usd"] == pytest.approx(0.4)


def test_measured_result_refuses_settlement(tmp_path):
    store = RunStore(tmp_path, "r1")
    store.initialize({"package": "p", "digest": "d"})
    ledger = CallLedger(store)
    ledger.reserve("op-1-a", "op-1", True, "claude-cli")
    ledger.finish("op-1-a", TurnResult(
        TurnStatus.OK, 0, "", "", (), 0.0, usage=COST,
    ), None)
    with pytest.raises(RunStoreError):
        ledger.abandon("op-1-a", 0.4)
    assert settlements(store) == []


def test_invalid_settlement_is_named(tmp_path):
    store, ledger = ledger_with_timeout(tmp_path)
    (store.run_dir / "calls" / "op-1-a-settlement.json").write_text(
        '{"upper_bound": {}}'
    )
    with pytest.raises(RecordViolation, match="op-1-a-settlement.json"):
        ledger.totals()


def test_evidence_of_another_call_keeps_the_gap(tmp_path):
    store, ledger = ledger_with_timeout(tmp_path, "fake")
    ledger.record_usage("op-1-a", _event(), "turn:op-1-a", summary=True)
    ledger.reconcile("op-1-a", {"usage": COST})
    ledger.reserve("op-1-b", "op-1", True, "fake")
    ledger.finish("op-1-b", TIMEOUT, "Zeitgrenze")

    totals = ledger.totals()

    assert totals["unknown_usage_calls"] == ["op-1-b"]
    assert any(UNKNOWN in gap for gap in totals["gaps"])
    report = {c.call_id: c for c in ledger.usage_report().calls}
    assert "measurement_missing" in report["op-1-b"].gaps
    assert report["op-1-b"].evidence_refs == ()


@pytest.mark.parametrize("measure", [Measure.BUDGET, Measure.CALLS])
def test_meter_passes_unknown_calls(tmp_path, measure):
    store, _ = ledger_with_timeout(tmp_path)
    executor = MockAnswers(
        ExecutorSpec("fake", "fake", frozenset({measure})), []
    )
    measurement = Meter(store, {"review": executor}).measure("review")
    assert measurement["unknown_usage_calls"] == ["op-1-a"]
