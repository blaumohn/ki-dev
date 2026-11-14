"""Gemeinsame Testdoppel der noch nicht migrierten Schutztests."""

from __future__ import annotations

import json

from ki_dev.adapter.executors.contract import (
    ContextMeasurement,
    ContextStatus,
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.flow_ops.implement.runtime import (
    RunRuntime,
    StaticEvidenceCollector,
)
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from tests.test_runner_runtime import _context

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
