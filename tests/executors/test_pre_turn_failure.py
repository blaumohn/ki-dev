"""Merkmal ``pre_turn_failure`` an allen Ausgängen vor dem Turn und
sein Abschluss im Ledger ohne Verbrauch und ohne Lücke."""

import pytest

from ki_dev.adapter.executors import (
    ClaudeCliAdapter,
    CodexCliAdapter,
    Effort,
)
from ki_dev.adapter.executors.contract import (
    TurnBudget,
    TurnRequest,
    TurnResult,
    TurnStatus,
)
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.call_proof import unstarted_blocker
from ki_dev.runner.limits import CALL_DEFAULTS


def _request(tmp_path, timeout_s=60.0):
    return TurnRequest(
        session_id=None, model="m", effort=Effort.LOW, message="x",
        workdir=tmp_path, env={},
        budget=TurnBudget(**{**CALL_DEFAULTS, "timeout_s": timeout_s}),
    )


def _probe(stdout, status=TurnStatus.OK):
    turns = []

    def run(argv, *, stdin, timeout_s, cwd, env):
        del stdin, cwd, env
        if argv[-1] != "--version":
            turns.append(argv)
        return TurnResult(status, 0, stdout, "", tuple(argv), 0.1)

    return run, turns


@pytest.mark.parametrize("cls", [ClaudeCliAdapter, CodexCliAdapter])
@pytest.mark.parametrize("case", ["probe_failed", "unverified"])
def test_failure_before_turn_is_marked(tmp_path, cls, case):
    if case == "probe_failed":
        run, turns = _probe("", TurnStatus.TIMEOUT)
    else:
        run, turns = _probe("0.0.1 (Claude Code)\ncodex-cli 0.0.1\n")
    adapter = cls(executable="cli", runner=run)

    request = _request(tmp_path)
    _version, result, ran = adapter.send_metered_turn(request)

    assert not ran and turns == []
    assert result.status is TurnStatus.START_ERROR
    assert result.pre_turn_failure is True


def test_deadline_exhausted_by_probe_stays_timeout_and_is_marked(
    tmp_path, monkeypatch,
):
    clock = iter([0.0, 120.0])
    monkeypatch.setattr(
        "ki_dev.adapter.executors.base.time.monotonic",
        lambda: next(clock),
    )
    pin = ClaudeCliAdapter.cli_version_pin
    run, turns = _probe(f"{pin} (Claude Code)\n")
    adapter = ClaudeCliAdapter(executable="claude", runner=run)

    request = _request(tmp_path)
    _version, result, ran = adapter.send_metered_turn(request)

    assert not ran and turns == []
    assert result.status is TurnStatus.TIMEOUT
    assert result.pre_turn_failure is True


def test_started_turn_result_is_not_marked():
    result = TurnResult(TurnStatus.TIMEOUT, None, "", "", (), 1.0)
    assert result.pre_turn_failure is False


def test_ledger_books_unstarted_timeout_without_usage_or_gap(tmp_path):
    store = RunStore(tmp_path, "t")
    ledger = CallLedger(store)
    ledger.reserve("op-00000001-a", "op-00000001", True, "claude-cli")
    ledger.finish("op-00000001-a", TurnResult(
        TurnStatus.TIMEOUT, None, "", "", (), 60.0,
        error="Frist verbraucht", pre_turn_failure=True,
    ), None)

    result = store._load_json(
        store.run_dir / "calls" / "op-00000001-a-result.json"
    )
    assert result["status"] == "timeout"
    assert result["started"] is False and result["usage"] is None
    totals = ledger.totals()
    assert totals["calls"] == 0 and totals["gaps"] == []
    assert totals["cost_usd"] == 0 and totals["tokens"] == 0
    report = ledger.usage_report()
    assert report.total == 0
    # Ohne Zurechnung bleibt nur fehlende Provenienz, keine Lücke.
    assert all(
        set(call.gaps) <= {"attribution_missing"}
        for call in report.calls
    )
    assert unstarted_blocker(
        store, "op-00000001-a", "op-00000001"
    ) is None


def test_ledger_books_started_timeout_as_started(tmp_path):
    store = RunStore(tmp_path, "t")
    ledger = CallLedger(store)
    ledger.reserve("op-00000001-a", "op-00000001", True, "claude-cli")
    ledger.finish("op-00000001-a", TurnResult(
        TurnStatus.TIMEOUT, None, "", "", (), 60.0,
    ), None)

    assert ledger.totals()["gaps"]
    assert "Feld started" in unstarted_blocker(
        store, "op-00000001-a", "op-00000001"
    )
