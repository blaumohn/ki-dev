"""Fehler vor dem Senden schließen die Reservierung ohne Aufruf ab."""

import json
from dataclasses import replace

from ki_dev.adapter.mock import MockAnswers
from ki_dev.handoff_limit import (
    REPO_ORIGIN,
    BaseLimit,
    check_base_length,
)
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from tests.executor_specs import LOCAL
from tests.test_runner_dispatch import _answer
from tests.test_runner_dispatch_budget import Booked, _booked_runner


def test_long_handoff_stops_without_a_gap_and_resumes(tmp_path):
    worker = Booked(["done"])
    review = MockAnswers(LOCAL, [_answer("PASS")])
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})
    content = ["123456"]

    def render(_handoff):
        check_base_length(content[0], BaseLimit(5, REPO_ORIGIN), ())
        return content[0]

    run.turns = replace(run.turns, render=render)
    run.effects.turns = run.turns
    halt = run.start({}, "implement")

    assert halt["status"] == "stopped"
    assert "HandoffBaseTooLongError" in halt["reason"]
    calls = tmp_path / "b" / "calls"
    assert len(list(calls.glob("*-start.json"))) == 1
    result_path, = calls.glob("*-result.json")
    assert json.loads(result_path.read_text())["started"] is False
    assert not CallLedger(RunStore(tmp_path, "b")).totals()["gaps"]
    assert not worker.prompts

    content[0] = "kurz"
    resumed = _booked_runner(
        tmp_path, {"worker": worker, "review": review}
    )
    resumed.turns = replace(resumed.turns, render=render)
    resumed.effects.turns = resumed.turns
    assert resumed.resume()["status"] == "finished"
    assert worker.prompts == ["kurz"]
    assert len(list(calls.glob("*-start.json"))) == 2
    assert len(list(calls.glob("*-result.json"))) == 2


def test_normal_call_records_start_before_ask_and_result(tmp_path):
    worker = Booked(["done"])
    review = MockAnswers(LOCAL, [_answer("PASS")])
    run = _booked_runner(tmp_path, {"worker": worker, "review": review})

    assert run.start({}, "implement")["status"] == "finished"
    call_id = worker.seen_call_id
    assert worker.seen_files == [f"{call_id}-start.json"]
    result_path = tmp_path / "b" / "calls" / f"{call_id}-result.json"
    assert result_path.exists()


