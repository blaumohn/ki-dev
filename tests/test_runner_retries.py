"""Erkannte Fehler wiederholen als Kanten der Lauf-Maschine."""

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.handoff.package import AnswerError
from ki_dev.runner.events import check_conformance
from ki_dev.runner.protocol import RUN_DOC, RunModel
from tests.executor_specs import LOCAL
from tests.test_runner_dispatch import FLOW, _answer, _runner


class FailingExecutor:
    spec = LOCAL

    def __init__(self, failures, error):
        self.failures = failures
        self.error = error
        self.keys = []

    def ask(self, request):
        self.keys.append(request.key)
        if len(self.keys) <= self.failures:
            raise self.error
        return _answer("done").replace("{attempt}", request.key)



def test_process_errors_repeat_worker_with_the_same_attempt(
    tmp_path,
):
    worker = FailingExecutor(2, OSError("exit 1"))
    review = MockAnswers(LOCAL, [_answer("PASS")])
    run = _runner(tmp_path, {"worker": worker, "review": review})
    assert run.start({})["status"] == "finished"
    assert worker.keys == ["b:1"] * 3
    events = run.store.load_events()
    retries = [e for e in events if e["event"] == "process_error"]
    assert len(retries) == 2
    assert all(e["state"] == "started" for e in retries)
    assert all(e["target"] == "prepared" for e in retries)
    assert check_conformance(FLOW, events, RUN_DOC) == []


def test_third_process_error_stops_and_resume_resets_counts(tmp_path):
    worker = FailingExecutor(5, OSError("exit 1"))
    review = MockAnswers(LOCAL, [_answer("PASS")])
    run = _runner(tmp_path, {"worker": worker, "review": review})
    halt = run.start({})
    assert halt["status"] == "stopped"
    assert halt["reason"] == (
        "Prozessfehler (3/3): OSError: exit 1"
    )
    pending = run.store.load_record()["pending"]
    assert pending["process_retry"] == 3
    assert pending["protocol_attempt"] == 0
    # Auch nach Neuladen: zwei neue Fehler sind wieder erlaubt.
    resumed = _runner(tmp_path, {"worker": worker, "review": review})
    assert resumed.resume()["status"] == "finished"
    assert len(worker.keys) == 6
    assert set(worker.keys) == {"b:1"}
    events = run.store.load_events()
    assert check_conformance(FLOW, events, RUN_DOC) == []


@pytest.mark.parametrize("answer_error", [False, True])
def test_third_invalid_review_answer_stops(tmp_path, answer_error):
    review = MockAnswers(LOCAL, ["Fließtext"] * 3)
    run = _runner(tmp_path, {"review": review})
    if answer_error:
        def read(handoff, answer):
            raise AnswerError("Fließtext statt Antwort")

        object.__setattr__(run.turns, "read", read)
    halt = run.start({}, "implement.review")
    assert halt["status"] == "stopped"
    assert "Protokollfehler (3/3)" in halt["reason"]
    assert len(review.prompts) == 3
    assert run.store.load_record()["pending"]["protocol_attempt"] == 3
    events = run.store.load_events()
    assert len([
        e for e in events
        if e["event"] == "protocol_error"
        and e["state"] == "started" and e["target"] == "prepared"
    ]) == 3
    assert check_conformance(FLOW, events, RUN_DOC) == []


@pytest.mark.parametrize("limit", [1, 2, 3, 5])
def test_retry_guards_stop_on_the_configured_error(limit):
    model = RunModel(limits={"run": {
        "process_retries": limit, "protocol_attempts": limit,
    }})
    model.hold_operation({})
    for number in range(limit):
        assert model.process_retries_left() == (number + 1 < limit)
        assert model.protocol_attempts_left() == (number + 1 < limit)
        model.count_process_retry()
        model.count_protocol_attempt()
    model.reset_error_counts()
    assert model.pending["process_retry"] == 0
    assert model.pending["protocol_attempt"] == 0


@pytest.mark.parametrize("answer_error", [False, True])
def test_rejection_reaches_the_next_attempt_without_answer_schema(
    tmp_path, answer_error,
):
    assert FLOW.state("implement.review").answer_schema is None
    review = MockAnswers(LOCAL, ["Fließtext", _answer("PASS")])
    run = _runner(tmp_path, {"review": review})
    if answer_error:
        def read(handoff, answer):
            if answer == "Fließtext":
                raise AnswerError("Fließtext statt Antwort")
            return {}, "PASS"

        object.__setattr__(run.turns, "read", read)
    halt = run.start({"facts": ["full_checks"]}, "implement.review")
    assert halt["status"] == "finished"
    first, second = review.prompts
    assert "Protokollfehler" not in first
    [error] = [
        e for e in run.store.load_events()
        if e["event"] == "protocol_error"
    ]
    assert second == (
        f"{first.rstrip()}\n\nProtokollfehler: {error['reason']}\n"
    )
    if answer_error:
        assert "Fließtext statt Antwort" in second


def test_rejection_of_an_earlier_turn_stays_with_its_operation(
    tmp_path,
):
    worker = MockAnswers(LOCAL, ["Fließtext", _answer("done")])
    review = MockAnswers(LOCAL, [_answer("PASS")])
    run = _runner(tmp_path, {"worker": worker, "review": review})
    assert run.start({})["status"] == "finished"
    assert "Protokollfehler: " in worker.prompts[1]
    [prompt] = review.prompts
    assert prompt.split()[1] == "implement.review"
    assert "Protokollfehler" not in prompt
