from __future__ import annotations

import json
from pathlib import Path

import pytest

from ki_dev.adapter.agent import (
    AgentWorker,
)
from ki_dev.adapter.contract import (
    RunTask,
)
from ki_dev.adapter.executors import Effort
from ki_dev.adapter.executors.contract import (
    TurnResult,
    TurnStatus,
)
from ki_dev.flow_ops.implement.machine import Limits
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.safety import SafetyLimits
from ki_dev.runner.stagnation import stagnation_reason
from ki_dev.usage import (
    CounterScope,
    TokenCounts,
    UsageEvent,
    UsageStatus,
)
from tests.executor_specs import spec_for
from tests.runner_safety_helpers import (
    USAGE,
    Executor,
    runtime,
)
from tests.runtime_fakes import (
    FakeReviewer,
    FakeWorker,
    _task,
)


@pytest.mark.parametrize("failed", [False, True])
def test_reservation_stays_locked_between_record_usage_and_finish(
    tmp_path, monkeypatch, failed
):
    """ki-dev-ablauf-wu0.3 Nachreview: ``finish()`` (das die
    "ungeklaert"-Sperre aus ``reserve()`` loescht) darf erst NACH dem
    Verbrauchsbeleg geschrieben werden -- sonst rutscht eine
    Reservierung in genau diesem Fenster durch, obwohl ein
    PARTIAL-Beleg sie sperren muesste; ein Prozessabbruch dazwischen
    liesse diese Sperrinformation dauerhaft fehlen. Betrifft
    ``RunRuntime._metered_operation`` in beiden Zweigen (Erfolg und
    Fehlerpfad).
    """
    event = UsageEvent(
        UsageStatus.PARTIAL,
        "fake",
        "cli_result",
        CounterScope.CALL_TOTAL,
        cli_version="0.0.0",
        session_id="worker",
        tokens=TokenCounts(
            fresh_input=10,
            cache_read=100,
            cache_creation=30,
            output=20,
        ),
    )
    result = (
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
        if failed
        else TurnResult(
            TurnStatus.OK,
            0,
            "fertig",
            "",
            (),
            1.0,
            usage=USAGE,
            usage_event=event,
        )
    )
    executor = Executor(result)
    worker = AgentWorker(
        executor, "worker", "model", Effort.LOW,
        spec=spec_for(executor),
    )
    reviewer = FakeReviewer(["PASS"])

    # Fuer jeden ``finish()``-Aufruf festhalten, ob der Verbrauchs-
    # beleg fuer denselben ``call_id`` in diesem Moment bereits auf
    # der Platte steht. Bei richtiger Reihenfolge (Beleg vor
    # ``finish()``) ist das fuer jeden Aufruf, der am Ende ueberhaupt
    # einen Beleg bekommt, immer schon der Fall -- bei der im Befund
    # beschriebenen falschen Reihenfolge (``finish()`` vor dem Beleg)
    # waere es an dieser Stelle noch ``False``.
    entries: list[tuple[str, bool]] = []
    original = CallLedger.finish

    def spy(self, call_id_arg, *args, **kwargs):
        value = original(self, call_id_arg, *args, **kwargs)
        entries.append(
            (call_id_arg, bool(self.store.load_usage(call_id_arg)))
        )
        return value

    monkeypatch.setattr(CallLedger, "finish", spy)

    with runtime(tmp_path, worker, reviewer) as run:
        run.start(_task("guard"), Limits(process_retries=3))

    report = CallLedger(RunStore(tmp_path, "guard")).usage_report()
    recorded_ids = {
        call.call_id for call in report.calls if call.evidence_refs
    }
    assert recorded_ids
    for call_id, had_usage_when_finished in entries:
        if call_id in recorded_ids:
            assert had_usage_when_finished, (
                f"finish() fuer {call_id} lief vor dem "
                "Verbrauchsbeleg -- Sperrinformation kann bei einem "
                "Prozessabbruch dazwischen verloren gehen"
            )



def test_stagnant_same_reference_stops_before_next_build(tmp_path):
    worker = FakeWorker()
    reviewer = FakeReviewer(["fix"] * 5)
    with runtime(
        tmp_path,
        worker,
        reviewer,
        safety_limits=SafetyLimits(
            max_failed_corrections=10, max_stagnant_changes=3
        ),
    ) as run:
        result = run.start(_task("guard"), Limits(changes_rounds=5))
    assert result.status == "paused_interactive"
    assert "Stillstand" in result.detail
    assert "AC1" in result.detail
    # Drei CHANGES-Runden in Folge an derselben Referenz halten vor
    # dem vierten Bauaufruf an, unabhaengig von max_failed_corrections.
    assert worker.calls == reviewer.calls == 3
    handoffs = list((tmp_path / "guard" / "handoff").glob("*.json"))
    assert len(handoffs) == 1
    handoff = json.loads(handoffs[0].read_text())
    assert handoff["open_requirement_ref"] == "AC1"
    assert handoff["needed_decision"] in result.detail
    assert handoff["acceptance_criteria"] == ["Kriterium 1"]



def test_changing_reference_is_not_treated_as_stagnation(tmp_path):
    task = RunTask(
        "guard",
        "Auftrag",
        ("bd:jbr.2",),
        Path("/work"),
        "write",
        acceptance_criteria=("Kriterium 1", "Kriterium 2"),
    )
    worker = FakeWorker()
    reviewer = FakeReviewer(
        [
            ("fix", "AC1"),
            ("fix", "AC2"),
            ("fix", "AC1"),
            "PASS",
        ]
    )
    with runtime(
        tmp_path,
        worker,
        reviewer,
        safety_limits=SafetyLimits(
            max_agent_calls=20,
            max_failed_corrections=10,
            max_stagnant_changes=2,
        ),
    ) as run:
        result = run.start(task, Limits(changes_rounds=5))
    assert result.status == "passed"
    assert worker.calls == reviewer.calls == 4



def test_stagnation_reason_persists_across_fresh_store_instances(
    tmp_path,
):
    """Der Stillstand wird aus persistierten Nachrichten neu berechnet,
    nicht aus Prozessspeicher; ein Neustart/Sitzungswechsel setzt die
    Serie deshalb nicht zurueck.

    Der Aufrufer persistiert die aktuelle Entscheidung immer VOR dem
    Aufruf von ``stagnation_reason`` (siehe dessen Docstring); die
    dritte gleichlautende Nachricht hier steht fuer genau diese schon
    gespeicherte aktuelle Entscheidung.
    """
    store = RunStore(tmp_path, "run-x")
    for round_id in (1, 2, 3):
        store.write_message(
            f"r{round_id:04d}-review-a0000",
            {
                "run_id": "run-x",
                "round_id": round_id,
                "event": "fix",
                "verdict": "CHANGES",
                "detail": "x",
                "requirement_ref": "AC1",
            },
        )

    fresh_store = RunStore(tmp_path, "run-x")
    reason = stagnation_reason(
        fresh_store, verdict="CHANGES", requirement_ref="AC1", limit=3
    )
    assert reason is not None
    assert "AC1" in reason
    assert "seit 3 Korrekturrunden in Folge verletzt" in reason

    below_limit = stagnation_reason(
        fresh_store, verdict="CHANGES", requirement_ref="AC1", limit=4
    )
    assert below_limit is None



def test_stagnation_reason_ignores_non_matching_history(tmp_path):
    store = RunStore(tmp_path, "run-y")
    store.write_message(
        "r0001-review-a0000",
        {
            "run_id": "run-y",
            "round_id": 1,
            "event": "fix",
            "verdict": "CHANGES",
            "detail": "x",
            "requirement_ref": "AC2",
        },
    )
    store.write_message(
        "r0002-review-a0000",
        {
            "run_id": "run-y",
            "round_id": 2,
            "event": "fix",
            "verdict": "CHANGES",
            "detail": "x",
            "requirement_ref": "AC1",
        },
    )
    assert (
        stagnation_reason(
            store, verdict="CHANGES", requirement_ref="AC1", limit=2
        )
        is None
    )
    assert (
        stagnation_reason(
            store, verdict="PASS", requirement_ref=None, limit=1
        )
        is None
    )



