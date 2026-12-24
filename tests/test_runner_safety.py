from __future__ import annotations

import json
from dataclasses import replace

import pytest

from ki_dev.adapter.contract import AgentTurnError
from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.adapter.mock import MockAnswers
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.events import check_conformance
from ki_dev.runner.protocol import RUN_DOC
from ki_dev.runner.safety import SafetyLimits, SafetyStop
from ki_dev.usage import (
    CounterScope,
    TokenCounts,
    UsageEvent,
    UsageStatus,
)
from tests.executor_specs import LOCAL
from tests.test_runner_dispatch import FLOW, _answer
from tests.test_runner_dispatch_budget import Booked, _booked_runner

USAGE = {
    "input_tokens": 10,
    "output_tokens": 20,
    "cache_read_input_tokens": 100,
    "cache_creation_input_tokens": 30,
    "cost_usd": 0.2,
}


class Recorded(Booked):
    """Booked mit einem zum Verbrauch passenden normalisierten Beleg."""

    def __init__(self, events=(), *, error=None, event=None):
        super().__init__(events, usage=USAGE, error=error)
        self.event = event

    def ask(self, request):
        try:
            return super().ask(request)
        finally:
            if self.last_result is not None:
                self.last_result = replace(
                    self.last_result, usage_event=self.event
                )


def _event():
    return UsageEvent(
        UsageStatus.MEASURED,
        "fake",
        "cli_result",
        CounterScope.CALL_TOTAL,
        cli_version="2.1.272",
        session_id=Booked.session_id,
        tokens=TokenCounts(
            fresh_input=10,
            cache_read=100,
            cache_creation=30,
            output=20,
        ),
    )


def _failure():
    return AgentTurnError(TurnResult(
        TurnStatus.NONZERO_EXIT,
        1,
        "",
        "rate_limit: five_hour",
        (),
        2.0,
        error="session limit",
        usage=USAGE,
    ))


def _failing_runner(tmp_path, role, *, event=None):
    agent = Recorded(error=_failure(), event=event)
    executors = {
        "worker": MockAnswers(LOCAL, [_answer("done")]),
        "review": MockAnswers(LOCAL, [_answer("PASS")]),
        role: agent,
    }
    return _booked_runner(tmp_path, executors), agent


def test_negative_ledger_cost_is_a_gap_and_blocks_next_call(tmp_path):
    store = RunStore(tmp_path, "guard")
    ledger = CallLedger(store)
    ledger.reserve("call-1", "worker", True)
    malformed = {**USAGE, "cost_usd": -1}
    store._write_once(
        store.run_dir / "calls" / "call-1-result.json",
        {
            "status": "ok", "started": True, "duration_s": 1.0,
            "usage": malformed, "error": None,
        },
    )
    totals = ledger.totals()
    assert any(
        "Ungueltiger Verbrauch: cost_usd" in gap
        for gap in totals["gaps"]
    )
    with pytest.raises(SafetyStop, match="Ungueltiger Verbrauch"):
        ledger.reserve(
            "call-2", "worker", True, limits=SafetyLimits()
        )


@pytest.mark.parametrize("role", ["worker", "review"])
def test_agent_failure_pauses_immediately_and_keeps_usage(
    tmp_path, role
):
    run, agent = _failing_runner(tmp_path, role)
    result = run.start({}, limits={"run": {"process_retries": 3}})

    assert result["status"] == "paused_interactive"
    assert "session limit" in result["reason"]
    assert "five_hour" in result["reason"]
    assert len(agent.prompts) == 1
    docs = [
        json.loads(p.read_text())
        for p in (run.store.run_dir / "calls").glob("*-result.json")
    ]
    assert len(docs) == 1
    assert docs[0]["usage"] == USAGE
    assert docs[0]["status"] == "nonzero_exit"


@pytest.mark.parametrize("role", ["worker", "review"])
def test_agent_failure_requires_answer_before_resume(tmp_path, role):
    run, _ = _failing_runner(tmp_path, role)
    run.start({}, limits={"run": {"process_retries": 3}})

    again, agent = _failing_runner(tmp_path, role)
    assert again.resume()["status"] == "paused_interactive"
    assert agent.prompts == []
    agent.error = None
    agent.events = ["done" if role == "worker" else "PASS"]
    result = again.answer()
    assert result["status"] == "finished"
    assert result["reason"] is None
    assert len(agent.prompts) == 1
    assert CallLedger(again.store).totals()["calls"] == 2
    assert check_conformance(
        FLOW, again.store.load_events(), RUN_DOC
    ) == []


@pytest.mark.parametrize("role", ["worker", "review"])
def test_agent_failure_still_records_normalized_usage_event(
    tmp_path, role
):
    """Verbrauch desselben Turns bleibt auch beim Abbruch erhalten."""
    event = _event()
    run, agent = _failing_runner(tmp_path, role, event=event)
    result = run.start({}, limits={"run": {"process_retries": 3}})

    assert result["status"] == "paused_interactive"
    report = CallLedger(run.store).usage_report()
    assert report.total == event.tokens.total
    recorded = [call for call in report.calls if call.evidence_refs]
    assert len(recorded) == len(agent.prompts) == 1
    assert set(recorded[0].gaps) <= {"attribution_missing"}


def test_successful_review_turn_records_usage_event(tmp_path):
    event = _event()
    review = Recorded(["PASS"], event=event)
    worker = MockAnswers(LOCAL, [_answer("done")])
    run = _booked_runner(
        tmp_path, {"worker": worker, "review": review}
    )
    result = run.start({})

    assert result["status"] == "finished"
    ledger = CallLedger(run.store)
    report = ledger.usage_report()
    assert report.total == event.tokens.total
    recorded = [call for call in report.calls if call.evidence_refs]
    assert len(recorded) == 1
    assert recorded[0].reconciliation == "summary_only"
    assert set(recorded[0].gaps) <= {"attribution_missing"}
    ledger.reserve(
        "call-danach", "review", True, "fake", limits=SafetyLimits()
    )


def test_two_failed_corrections_stop_before_fourth_build(tmp_path):
    worker = MockAnswers(LOCAL, [_answer("done")] * 4)
    review = MockAnswers(LOCAL, [_answer("fix")] * 4)
    run = _booked_runner(
        tmp_path, {"worker": worker, "review": review}
    )
    result = run.start({}, limits={"flow": {"changes_rounds": 5}})

    assert result["status"] == "paused_interactive"
    assert "Korrekturen" in result["data"]["escalation_detail"]
    assert len(worker.prompts) == len(review.prompts) == 3
    # Ohne Antwort darf ein neuer Runner keinen vierten Bau starten.
    again = _booked_runner(
        tmp_path, {"worker": worker, "review": review}
    )
    assert again.resume()["status"] == "paused_interactive"
    assert len(worker.prompts) == len(review.prompts) == 3


@pytest.mark.parametrize("limit", [60, 61])
def test_cache_reads_do_not_count_against_the_token_limit(
    tmp_path, limit
):
    """60 frische Tokens zählen; die 100 Cache-Tokens zählen nicht."""
    worker = Recorded(["done"], event=_event())
    review = Recorded(["PASS"], event=_event())
    run = _booked_runner(
        tmp_path, {"worker": worker, "review": review}
    )
    result = run.start(
        {}, limits={"run": {"max_fresh_tokens": limit}}
    )

    assert len(worker.prompts) == 1
    if limit == 60:
        assert result["status"] == "stopped"
        assert result["reason"] == (
            "Token-Grenze erreicht: 60 "
            "(Profil: limits.run.max_fresh_tokens = 60)"
        )
        assert review.prompts == []
    else:
        assert result["status"] == "finished"
        assert len(review.prompts) == 1


def test_reconcile_rejects_cost_beyond_float(tmp_path):
    ledger = CallLedger(RunStore(tmp_path, "r"))
    ledger.reserve("call-1", "worker", True, "claude-cli")
    with pytest.raises(
        SafetyStop, match="Ungueltiger Verbrauch: cost_usd",
    ):
        ledger.reconcile("call-1", {
            "usage": {**USAGE, "cost_usd": 10**400},
        })
