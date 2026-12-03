"""Kontextgrenzen gelten vor Aufruf und Budgetreservierung."""

from dataclasses import replace

from ki_dev.adapter.executors import Effort
from ki_dev.adapter.executors.contract import (
    ContextMeasurement,
    ContextStatus,
)
from tests.agent_session_factory import agent_session
from tests.executor_specs import BOOKED, spec_for
from tests.guard_helpers import (
    MeasuringBooked,
    SessionTransport,
    answer_decision,
    assert_guard_stop,
    decision_runner,
    halt_note,
)
from tests.test_runner_dispatch_budget import _booked_runner


def test_context_at_limit_blocks_call_and_writes_structured_handoff(
    tmp_path,
):
    worker = MeasuringBooked(["done"])
    worker.context = ContextMeasurement(ContextStatus.MEASURED, 80_000)
    review = MeasuringBooked(["PASS"])
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    # Ohne Pausen hält schon die erste Überschreitung im Schutzhalt.
    result = run.start(
        {}, limits={"role": {"worker": {"max_context_pauses": 0}}}
    )

    assert_guard_stop(
        run, result,
        "Kontextgrenze erreicht für worker: gemessen 80000 "
        ">= Grenze 80000",
    )
    assert worker.prompts == review.prompts == []
    assert not (run.store.run_dir / "calls").exists()


def test_new_sessions_start_without_a_prior_measurement(tmp_path):
    transports = {
        "worker": SessionTransport("done", "neu-bau"),
        "review": SessionTransport("PASS", "neu-review"),
    }
    agents = {
        role: agent_session(
            transport, None, "model", Effort.LOW,
            spec=replace(BOOKED, measures=spec_for(transport).measures),
        )
        for role, transport in transports.items()
    }
    run = _booked_runner(tmp_path, agents)
    assert run.start({})["status"] == "finished"
    assert agents["worker"].session_id == "neu-bau"
    assert agents["review"].session_id == "neu-review"
    assert all(t.context_calls == 0 for t in transports.values())
    assert all(t.calls == 1 for t in transports.values())


def test_small_context_without_other_blocker_continues_same_session(
    tmp_path,
):
    worker = MeasuringBooked(["done"])
    review = MeasuringBooked(["PASS"])
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    assert run.start({})["status"] == "finished"
    assert len(worker.prompts) == len(review.prompts) == 1
    assert worker.session_id == review.session_id == "sess-1"
    assert not list((run.store.run_dir / "handoffs").glob("*.json"))


def test_small_context_with_needs_decision_still_writes_handoff(
    tmp_path,
):
    worker = MeasuringBooked(["done", "done"])
    review = MeasuringBooked(["decision", "PASS"])
    run = decision_runner(tmp_path, worker, review)
    waiting = run.start({})
    assert waiting["status"] == "awaiting_input"
    assert waiting["state"] == "implement.decision"
    assert halt_note(run)["state"] == "implement.decision"

    assert answer_decision(tmp_path, run)["status"] == "finished"
    assert worker.session_id == review.session_id == "sess-1"


def test_unavailable_measurement_blocks_and_is_not_treated_as_small(
    tmp_path,
):
    worker = MeasuringBooked(["done"])
    worker.context = ContextMeasurement(
        ContextStatus.UNAVAILABLE,
        detail="Claude-Sitzungsverbrauch fehlt oder ist mehrdeutig",
    )
    run = _booked_runner(tmp_path, {"worker": worker})
    assert_guard_stop(
        run, run.start({}), "Kontextmessung", "fehlt", "mehrdeutig",
        "session=sess-1",
    )
    assert worker.prompts == []
    assert not (run.store.run_dir / "calls").exists()


def test_undeclared_context_is_never_measured(tmp_path):
    worker = MeasuringBooked(["done"], transport="codex-cli")
    review = MeasuringBooked(["PASS"], transport="codex-cli")
    for executor in (worker, review):
        executor.context = ContextMeasurement(ContextStatus.UNAVAILABLE)
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    assert run.start({})["status"] == "finished"
    assert len(worker.prompts) == len(review.prompts) == 1
    assert worker.context_calls == review.context_calls == 0


def test_declared_context_without_support_blocks(tmp_path):
    worker = MeasuringBooked(["done"])
    worker.context = ContextMeasurement(ContextStatus.UNSUPPORTED)
    run = _booked_runner(tmp_path, {"worker": worker})
    assert_guard_stop(
        run, run.start({}), "Kontextmessung", "unsupported"
    )
    assert worker.prompts == []
