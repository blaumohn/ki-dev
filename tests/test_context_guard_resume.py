"""Fortsetzungen messen erneut; ungültige Rollenbudgets scheitern."""

import pytest

from ki_dev.adapter.executors.contract import (
    ContextMeasurement,
    ContextStatus,
)
from ki_dev.flow.binding import BindingError
from tests.guard_helpers import (
    MeasuringBooked,
    answer_decision,
    decision_runner,
)
from tests.test_runner_dispatch_budget import _booked_runner


def test_resume_rechecks_context_instead_of_reusing_old_measurement(
    tmp_path,
):
    worker = MeasuringBooked(["done", "done"])
    review = MeasuringBooked(["decision", "PASS"])
    run = decision_runner(tmp_path, worker, review)
    assert run.start({})["status"] == "awaiting_input"
    assert len(worker.prompts) == len(review.prompts) == 1

    review.context = ContextMeasurement(ContextStatus.MEASURED, 80_000)
    result = answer_decision(tmp_path, run)
    assert result["status"] == "context_paused"
    assert "Kontextgrenze erreicht für review" in result["reason"]
    assert len(review.prompts) == 1
    assert review.context_calls == 2


def test_invalid_role_limits_fail_before_measurement(tmp_path):
    # Rollenbudgets sind jetzt validierte Laufdaten. Fehlende Angaben
    # erhalten Standardwerte; ein vorhandenes null bleibt ungültig.
    worker = MeasuringBooked(["done"])
    run = _booked_runner(tmp_path, {"worker": worker})
    with pytest.raises(BindingError, match=r"limits\.role\.worker"):
        run.start({}, limits={"role": {"worker": None}})
    assert worker.prompts == []
    assert worker.context_calls == 0
    assert run.store.load_record() is None
