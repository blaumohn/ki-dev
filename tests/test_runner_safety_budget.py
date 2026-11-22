from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

import pytest

from ki_dev.adapter.agent import (
    AgentReviewer,
    AgentWorker,
)
from ki_dev.adapter.executors import Effort
from ki_dev.adapter.executors.contract import (
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.registry import executor_specs
from ki_dev.flow_ops.implement.cli import (
    RunConfigError,
    start_run,
)
from ki_dev.flow_ops.implement.cli_adapters import _role
from ki_dev.flow_ops.implement.machine import Limits
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.quota_baseline import QuotaBaseline
from ki_dev.runner.safety import SafetyLimits, SafetyStop
from ki_dev.runner.stagnation import stagnation_reason
from tests.executor_specs import BOOKED, spec_for
from tests.runner_safety_helpers import (
    USAGE,
    Executor,
    _review_answer,
    runtime,
)
from tests.runtime_fakes import (
    FakeReviewer,
    FakeWorker,
    _task,
)


def test_stagnation_reason_reports_recorded_consumption(tmp_path):
    store = RunStore(tmp_path, "run-z")
    store.write_message(
        "r0001-review-a0000",
        {
            "run_id": "run-z",
            "round_id": 1,
            "event": "fix",
            "verdict": "CHANGES",
            "detail": "x",
            "requirement_ref": "AC1",
        },
    )
    (store.run_dir / "calls").mkdir(parents=True, exist_ok=True)
    store._write_once(
        store.run_dir / "calls" / "call-1-result.json",
        {"status": "ok", "usage": {**USAGE}},
    )
    store.write_message(
        "r0002-review-a0000",
        {
            "run_id": "run-z",
            "round_id": 2,
            "event": "fix",
            "verdict": "CHANGES",
            "detail": "x",
            "requirement_ref": "AC1",
        },
    )

    reason = stagnation_reason(
        store, verdict="CHANGES", requirement_ref="AC1", limit=2
    )

    assert reason is not None
    assert "160" in reason  # Summe aller Tokenarten aus USAGE
    assert "0.2" in reason  # cost_usd



def test_call_limit_survives_restart_and_answer(tmp_path):
    build = Executor(
        TurnResult(TurnStatus.OK, 0, "Bau", "", (), 1.0, usage=USAGE)
    )
    review = Executor(
        TurnResult(
            TurnStatus.OK, 0, _review_answer("fix"), "", (), 1.0,
            usage=USAGE,
        )
    )
    worker = AgentWorker(
        build, "worker", "model", Effort.LOW, spec=spec_for(build)
    )
    reviewer = AgentReviewer(
        review, "review", "model", Effort.LOW, spec=spec_for(review)
    )
    with runtime(
        tmp_path,
        worker,
        reviewer,
        safety_limits=SafetyLimits(max_agent_calls=2),
    ) as run:
        result = run.start(_task("guard"), Limits())
    assert result.status == "paused_interactive"
    with runtime(tmp_path, worker, reviewer) as run:
        result = run.resume("weiter")
    assert result.status == "paused_interactive"
    assert build.calls == review.calls == 1
    assert "Aufrufgrenze" in result.detail



@pytest.mark.parametrize(
    "limits,usage,match",
    [
        (SafetyLimits(max_fresh_tokens=60), USAGE, "Token-Grenze"),
        (SafetyLimits(max_claude_cost_usd=0.1), USAGE, "Kostengrenze"),
        (SafetyLimits(), None, "unbekannt"),
    ],
)
def test_budget_blocks_next_paid_call(tmp_path, limits, usage, match):
    executor = Executor(
        TurnResult(TurnStatus.OK, 0, "Bau", "", (), 1.0, usage=usage)
    )
    worker = AgentWorker(
        executor, "worker", "model", Effort.LOW,
        spec=spec_for(executor),
    )
    reviewer = FakeReviewer(["PASS"])
    reviewer.spec = BOOKED
    with runtime(
        tmp_path, worker, reviewer, safety_limits=limits
    ) as run:
        result = run.start(_task("guard"), Limits())
    assert result.status == "paused_interactive"
    assert match in result.detail
    assert executor.calls == 1
    assert reviewer.calls == 0



def test_legacy_run_cannot_silently_start_paid_work(tmp_path):
    store = RunStore(tmp_path, "old")
    store.initialize({"configuration": {}})
    with pytest.raises(SafetyStop, match="Altlauf"):
        CallLedger(store).reserve(
            "call-1", "worker", True, limits=CallLedger(store).limits()
        )
    assert not (store.run_dir / "calls").exists()



def test_started_call_without_result_is_not_free_after_restart(
    tmp_path,
):
    store = RunStore(tmp_path, "guard")
    store.initialize({"safety_limits": asdict(SafetyLimits())})
    CallLedger(store).reserve("call-1", "worker", True)
    with pytest.raises(SafetyStop, match="ungeklaert"):
        CallLedger(store).reserve(
            "call-2", "worker", True, limits=SafetyLimits()
        )


@pytest.mark.parametrize(
    "result,calls,has_gap",
    [
        ({"started": False}, 0, False),
        ({"started": True}, 1, True),
        ({}, 1, True),
        (None, 1, True),
    ],
    ids=["nicht-gestartet", "gestartet", "altbeleg", "offen"],
)
def test_call_count_requires_evidence_of_no_start(
    tmp_path, result, calls, has_gap
):
    store = RunStore(tmp_path, "count")
    ledger = CallLedger(store)
    ledger.reserve("call-1", "worker", True)
    if result is not None:
        store._write_once(
            store.run_dir / "calls/call-1-result.json", result
        )
    totals = ledger.totals()
    assert totals["calls"] == calls
    assert bool(totals["gaps"]) is has_gap



def test_concurrent_reservations_cannot_bypass_limit(tmp_path):
    store = RunStore(tmp_path, "guard")
    store.initialize({"safety_limits": asdict(SafetyLimits())})

    def reserve(number):
        try:
            CallLedger(store).reserve(
                f"call-{number}",
                "worker",
                True,
                limits=SafetyLimits(),
            )
            return True
        except SafetyStop:
            return False

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(reserve, range(2)))
    assert sorted(outcomes) == [False, True]



def test_reconcile_real_call_requires_usage(tmp_path):
    store = RunStore(tmp_path, "guard")
    store.initialize({"safety_limits": asdict(SafetyLimits())})
    ledger = CallLedger(store)
    ledger.reserve("call-1", "worker", True)
    with pytest.raises(SafetyStop, match="Verbrauchsnachweis"):
        ledger.reconcile("call-1", {"summary": "fertig"})
    ledger.reconcile("call-1", {"summary": "fertig", "usage": USAGE})
    ledger.reserve("call-2", "review", True)



def test_permission_error_is_not_retried(tmp_path):
    class BlockedBuilder(FakeWorker):
        def work(self, request):
            del request
            self.calls += 1
            raise PermissionError("Zugriff verweigert")

    worker = BlockedBuilder()
    with runtime(tmp_path, worker, FakeReviewer([])) as run:
        result = run.start(_task("guard"), Limits())
    assert result.status == "paused_interactive"
    assert "Zugriff verweigert" in result.detail
    assert worker.calls == 1



def test_start_pins_effective_role_budgets(monkeypatch, tmp_path):
    config = {
        "task": "Auftrag",
        "acceptance_criteria": ["Kriterium 1"],
        "workdir": str(tmp_path),
        "access_profile": "write",
        "worker": {
            "executor": "claude",
            "session_id": "w",
            "model": "m",
            "effort": "low",
        },
        "review": {
            "executor": "codex",
            "session_id": "r",
            "model": "m",
            "effort": "low",
        },
        "finalization": {
            "target_workdir": str(tmp_path),
            "target_ref": "refs/heads/main",
            "commit_message": "Abschluss",
            "data_mode": "file_proposal",
        },
    }
    seen = {}

    class Runtime:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def start(self, task, limits, *, manifest_extra):
            del task, limits
            seen.update(manifest_extra)

    monkeypatch.setattr(
        "ki_dev.flow_ops.implement.cli._runtime", lambda *_: Runtime()
    )
    start_run(config, run_id="pin", runs_dir=tmp_path)
    for role in ("worker", "review"):
        assert seen["configuration"][role]["budget"] == {
            "max_turns": 12,
            "max_budget_usd": 1.0,
            "max_context_tokens": 80_000,
            "timeout_s": 180.0,
            "max_usage_delta_percentage_points": 20.0,
        }



@pytest.mark.parametrize(
    "override",
    [
        {"timeout_s": float("nan")},
        {"timeout_s": 0},
        {"budget": {"max_turns": 0}},
        {"budget": {"typo": 1}},
    ],
)
def test_role_configuration_cannot_disable_bounds(override):
    with pytest.raises(RunConfigError):
        _role(
            {
                "executor": "claude",
                "model": "model",
                "session_id": "session",
                "effort": "low",
                **override,
            },
            executor_specs()["claude"],
        )



def test_quota_baseline_first_measurement_returns_zero_delta(tmp_path):
    store = RunStore(tmp_path, "run-x")
    baseline = QuotaBaseline(store)
    assert baseline.delta_percent("worker", 40.0, resets_at=1000) == 0.0



def test_quota_baseline_same_window_returns_growth(tmp_path):
    store = RunStore(tmp_path, "run-x")
    baseline = QuotaBaseline(store)
    baseline.delta_percent("worker", 40.0, resets_at=1000)
    assert (
        baseline.delta_percent("worker", 55.0, resets_at=1000) == 15.0
    )



