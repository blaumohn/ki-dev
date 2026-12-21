"""Messbare Testdoppel für die Grenzen des Paket-Ausführers."""

import json
from dataclasses import replace

from ki_dev.adapter.executors.contract import (
    ContextMeasurement,
    ContextStatus,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from tests.executor_specs import BOOKED, spec_for
from tests.test_runner_dispatch import Inbox, _answer
from tests.test_runner_dispatch_budget import (
    USAGE,
    Booked,
    _booked_runner,
)

FAR_FUTURE = 9_999_999_999


def quota(used_percent, resets_at=FAR_FUTURE):
    return QuotaMeasurement(
        QuotaStatus.MEASURED, used_percent, resets_at
    )


class MeasuringBooked(Booked):
    """Booked mit einstellbaren Messungen, ohne Grenzentscheidung."""

    def __init__(self, events=(), *, transport="claude-cli"):
        super().__init__(events)
        self.name = transport
        # Messwege wie beim Transport, Buchungsnachweis von Booked.
        self.spec = replace(BOOKED, measures=spec_for(self).measures)
        self.context = ContextMeasurement(ContextStatus.MEASURED, 100)
        self.quota = quota(0.0)
        self.context_calls = 0

    def measure_context(self):
        self.context_calls += 1
        return self.context

    def measure_quota(self):
        return self.quota


class SessionTransport:
    """Transport für den ersten Aufruf einer neuen AgentSession."""

    name = "claude-cli"
    answer_schema_cached = False

    def __init__(self, event, session_id):
        self.event = event
        self.session_id = session_id
        self.context_calls = 0
        self.calls = 0

    def measure_context(self, _session_id):
        self.context_calls += 1
        return ContextMeasurement(
            ContextStatus.UNAVAILABLE, detail="Sitzung fehlt"
        )

    def measure_quota(self, _session_id):
        return QuotaMeasurement(QuotaStatus.PENDING)

    def send_turn(self, request):
        self.calls += 1
        answer = json.dumps({
            "attempt": request.message.split()[-1],
            "event": self.event,
        })
        return TurnResult(
            TurnStatus.OK, 0, answer, "", (), 0.01,
            session_id=self.session_id, usage=USAGE,
        )


def halt_note(run):
    files = list((run.store.run_dir / "handoffs").glob("*.json"))
    assert len(files) == 1
    return json.loads(files[0].read_text(encoding="utf-8"))


def assert_guard_stop(run, result, *reasons):
    assert result["status"] == "stopped"
    for reason in reasons:
        assert reason in result["reason"]
    assert halt_note(run)["reason"] == result["reason"]
    assert any(
        row["event"] == "measured"
        and row["cond"] == ["!within_limits"]
        and row["target"] == "stopped"
        for row in run.store.load_events()
    )


def decision_runner(tmp_path, worker, review):
    return _booked_runner(tmp_path, {
        "worker": worker, "review": review, None: Inbox(),
    })


def answer_decision(tmp_path, run):
    executors = run.turns.executors
    attempt = run.model.pending["attempt"]
    executors[None].answers[attempt] = _answer("correct").replace(
        "{attempt}", attempt
    )
    return _booked_runner(tmp_path, executors).resume()
