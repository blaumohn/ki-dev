from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from ki_dev.adapter.agent import (
    AgentReviewer,
    AgentWorker,
)
from ki_dev.adapter.executors import Effort
from ki_dev.adapter.executors.contract import (
    ContextMeasurement,
    ContextStatus,
    QuotaMeasurement,
    QuotaStatus,
    TurnResult,
    TurnStatus,
)
from ki_dev.flow_ops.implement.machine import Limits
from ki_dev.flow_ops.implement.runtime import (
    RunResumeError,
    RunRuntime,
    StaticEvidenceCollector,
)
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from ki_dev.runner.safety import (
    CallLedger,
    SafetyLimits,
    SafetyStop,
)
from ki_dev.usage import (
    CounterScope,
    TokenCounts,
    UsageEvent,
    UsageStatus,
)
from tests.executor_specs import BOOKED, spec_for
from tests.test_runner_runtime import (
    FakeReviewer,
    FakeWorker,
    _context,
    _task,
)
from tests.turn_helpers import REVIEW_FINDINGS

USAGE = {
    "input_tokens": 10,
    "output_tokens": 20,
    "cache_read_input_tokens": 100,
    "cache_creation_input_tokens": 30,
    "cost_usd": 0.2,
}



class Executor:
    name = "fake"

    def __init__(self, result):
        self.result = result
        self.calls = 0

    def send_turn(self, request):
        self.calls += 1
        assert request.budget is not None
        return self.result

    def measure_context(self, session_id):
        del session_id
        return ContextMeasurement(ContextStatus.UNSUPPORTED)

    def measure_quota(self, session_id):
        del session_id
        return QuotaMeasurement(
            QuotaStatus.MEASURED,
            used_percent=0.0,
            resets_at=9_999_999_999,
        )



def runtime(tmp_path, worker, reviewer, **kwargs):
    return RunRuntime(
        RunStore(tmp_path, "guard"),
        worker,
        reviewer,
        StaticEvidenceCollector(
            tuple(_context(i) for i in range(1, 6))
        ),
        StaticFinalizer(),
        **kwargs,
    )



def _review_answer(event):
    return json.dumps(
        {
            "run_id": "guard",
            "round_id": 1,
            "event": event,
            "detail": "Befund",
            "requirement_ref": "AC1",
        }
    )



def test_negative_ledger_cost_is_a_gap_and_blocks_next_call(tmp_path):
    store = RunStore(tmp_path, "guard")
    store.initialize({"safety_limits": asdict(SafetyLimits())})
    ledger = CallLedger(store)
    ledger.reserve("call-1", "worker", True)
    malformed = {**USAGE, "cost_usd": -1}
    ledger.store._write_once(
        store.run_dir / "calls" / "call-1-result.json",
        {"status": "ok", "started": True, "duration_s": 1.0,
         "usage": malformed, "error": None},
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
    executor = Executor(
        TurnResult(
            TurnStatus.NONZERO_EXIT,
            1,
            "",
            "rate_limit: five_hour",
            (),
            2.0,
            error="session limit",
            usage=USAGE,
        )
    )
    worker = (
        AgentWorker(
            executor, "worker", "model", Effort.LOW,
            spec=spec_for(executor),
        )
        if role == "worker"
        else FakeWorker()
    )
    reviewer = (
        AgentReviewer(
            executor, "review", "model", Effort.LOW,
            spec=spec_for(executor),
        )
        if role == "review"
        else FakeReviewer(["PASS"])
    )
    with runtime(tmp_path, worker, reviewer) as run:
        result = run.start(_task("guard"), Limits(process_retries=3))
    assert result.status == "paused_interactive"
    assert "session limit" in result.detail
    assert "five_hour" in result.detail
    assert executor.calls == 1
    docs = [
        json.loads(p.read_text())
        for p in (tmp_path / "guard/calls").glob("*-result.json")
    ]
    assert any(d["usage"] == USAGE for d in docs)
    with (
        runtime(tmp_path, worker, reviewer) as run,
        pytest.raises(RunResumeError, match="Antwort"),
    ):
        run.resume()
    assert executor.calls == 1



@pytest.mark.parametrize("role", ["worker", "review"])
def test_agent_failure_still_records_normalized_usage_event(
    tmp_path, role
):
    """Ein vorgegebenes Fake-Event wird auch im Abbruchpfad verbucht.
    Die Adapterintegration prueft test_turn_usage_integration.py.
    """
    # Dieselben Kategorienwerte wie ``USAGE`` (der Legacy-Nachweis aus
    # demselben Turn): in der echten Anbindung stammen beide aus
    # derselben Rohantwort und duerfen sich nie widersprechen (siehe
    # tests/test_usage_accounting.py,
    # test_claude_call_total_summary_reconciles_with_legacy_usage).
    # ``provider="fake"`` deckt sich mit ``Executor.name`` ("fake" ist
    # in ``PROVIDER_FAMILY_BY_EXECUTOR`` nicht abgebildet und bleibt
    # deshalb sich selbst gleich).
    event = UsageEvent(
        UsageStatus.MEASURED,
        "fake",
        "cli_result",
        CounterScope.CALL_TOTAL,
        cli_version="2.1.272",
        session_id=role,
        tokens=TokenCounts(
            fresh_input=10,
            cache_read=100,
            cache_creation=30,
            output=20,
        ),
    )
    executor = Executor(
        TurnResult(
            TurnStatus.NONZERO_EXIT,
            1,
            "",
            "rate_limit: five_hour",
            (),
            2.0,
            error="session limit",
            usage=USAGE,
            usage_event=event,
        )
    )
    worker = (
        AgentWorker(
            executor, "worker", "model", Effort.LOW,
            spec=spec_for(executor),
        )
        if role == "worker"
        else FakeWorker()
    )
    reviewer = (
        AgentReviewer(
            executor, "review", "model", Effort.LOW,
            spec=spec_for(executor),
        )
        if role == "review"
        else FakeReviewer(["PASS"])
    )
    with runtime(tmp_path, worker, reviewer) as run:
        run.start(_task("guard"), Limits(process_retries=3))

    report = CallLedger(RunStore(tmp_path, "guard")).usage_report()
    assert report.total == event.tokens.total
    recorded = [call for call in report.calls if call.evidence_refs]
    assert len(recorded) == 1
    assert set(recorded[0].gaps) <= {"attribution_missing"}



def test_successful_review_turn_records_usage_event(tmp_path):
    """Ein vorgegebenes Fake-Event wird im Erfolgspfad verbucht.
    Die Adapterintegration prueft test_turn_usage_integration.py.
    """
    event = UsageEvent(
        UsageStatus.MEASURED,
        "fake",
        "cli_result",
        CounterScope.CALL_TOTAL,
        cli_version="2.1.272",
        session_id="review",
        tokens=TokenCounts(
            fresh_input=10,
            cache_read=100,
            cache_creation=30,
            output=20,
        ),
    )
    review_json = json.dumps(
        {
            "run_id": "guard",
            "round_id": 1,
            "event": "PASS",
            "detail": "",
            "requirement_ref": None,
            **REVIEW_FINDINGS,
        }
    )
    executor = Executor(
        TurnResult(
            TurnStatus.OK,
            0,
            review_json,
            "",
            (),
            1.0,
            usage=USAGE,
            usage_event=event,
        )
    )
    worker = FakeWorker()
    reviewer = AgentReviewer(
        executor, "review", "model", Effort.LOW,
        spec=spec_for(executor),
    )
    with runtime(tmp_path, worker, reviewer) as run:
        result = run.start(_task("guard"), Limits())

    assert result.status == "passed"
    store = RunStore(tmp_path, "guard")
    ledger = CallLedger(store)
    report = ledger.usage_report()
    assert report.total == event.tokens.total
    recorded = [call for call in report.calls if call.evidence_refs]
    assert len(recorded) == 1
    assert recorded[0].reconciliation == "summary_only"
    assert set(recorded[0].gaps) <= {"attribution_missing"}

    # Beweis, dass diese Gaps tatsaechlich nicht blockieren: eine
    # weitere Reservierung bleibt moeglich.
    ledger.reserve("call-danach", "review", True, "fake")



def test_two_failed_corrections_stop_before_fourth_build(tmp_path):
    worker = FakeWorker()
    reviewer = FakeReviewer(["fix"] * 4)
    with runtime(tmp_path, worker, reviewer) as run:
        result = run.start(_task("guard"), Limits(changes_rounds=5))
    assert result.status == "paused_interactive"
    assert "Korrekturen" in result.detail
    assert worker.calls == reviewer.calls == 3



def test_cache_reads_do_not_count_against_the_token_limit(tmp_path):
    """USAGE: 60 neue und 100 aus dem Cache gelesene Tokens."""
    executor = Executor(
        TurnResult(TurnStatus.OK, 0, "Bau", "", (), 1.0, usage=USAGE)
    )
    worker = AgentWorker(
        executor, "worker", "model", Effort.LOW,
        spec=spec_for(executor),
    )
    reviewer = FakeReviewer(["PASS"])
    reviewer.spec = BOOKED
    with runtime(
        tmp_path,
        worker,
        reviewer,
        safety_limits=SafetyLimits(max_fresh_tokens=61),
    ) as run:
        result = run.start(_task("guard"), Limits())
    assert "Token-Grenze" not in (result.detail or "")
    assert reviewer.calls == 1



