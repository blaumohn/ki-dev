"""Abgelehnte Rohantworten bleiben je Versuch nachvollziehbar."""

import json
from pathlib import Path

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.run_store import RunStore
from ki_dev.runner.events import check_conformance, validate_record
from ki_dev.runner.history import run_history
from ki_dev.runner.protocol import RUN_DOC
from tests.executor_specs import LOCAL
from tests.test_runner_dispatch import FLOW, _answer, _runner


def _errors(run):
    return [
        row
        for row in run.store.load_events()
        if row["region"] == "operation"
        and row["event"] == "protocol_error"
    ]


def _rejected(run, row):
    path = Path(row["answer_path"])
    assert not path.is_absolute()
    return json.loads((run.store.run_dir / path).read_text())


@pytest.mark.parametrize("length", [0, 19_999, 20_000, 20_001])
def test_rejected_answer_is_preserved_with_explicit_truncation(
    tmp_path,
    length,
):
    answer = ('ä\n"' * 7_000)[:length]
    review = MockAnswers(LOCAL, [answer, _answer("PASS")])
    run = _runner(tmp_path, {"review": review})
    assert run.start({}, "implement.preflight")["status"] == "finished"
    (row,) = _errors(run)
    assert _rejected(run, row) == {
        "answer": answer[:20_000],
        "truncated": length > 20_000,
    }
    assert row["reason"].startswith("JSONDecodeError:")
    for event in run.store.load_events():
        validate_record(event)
    assert (
        check_conformance(FLOW, run.store.load_events(), RUN_DOC) == []
    )


def test_each_failed_attempt_survives_stop_and_resume(tmp_path):
    review = MockAnswers(LOCAL, ["ungültig"] * 4 + [_answer("PASS")])
    run = _runner(tmp_path, {"review": review})
    assert run.start({}, "implement.preflight")["status"] == "stopped"
    first = _errors(run)
    assert len(first) == 3
    resumed = _runner(tmp_path, {"review": review})
    assert resumed.resume()["status"] == "finished"
    rows = _errors(resumed)
    assert rows[:3] == first
    paths = {row["answer_path"] for row in rows}
    assert len(paths) == 4
    assert (
        len(list((run.store.run_dir / "rejected").glob("*.json"))) == 4
    )
    assert all(
        _rejected(run, row)["answer"] == "ungültig" for row in rows
    )


def test_history_shows_reason_and_relative_path_once_per_attempt(
    tmp_path,
):
    review = MockAnswers(LOCAL, ["falsch"] * 3)
    run = _runner(tmp_path, {"review": review})

    def read(_handoff, _answer):
        raise ValueError(
            "Antwort verletzt\nden Vertrag: " + "Grund " * 30
        )

    object.__setattr__(run.turns, "read", read)
    assert run.start({}, "implement.preflight")["status"] == "stopped"
    history = run_history(run.store)
    for row in _errors(run):
        (line,) = [
            line for line in history if row["answer_path"] in line
        ]
        assert "Protokollfehler:" in line
        assert " ".join(row["reason"].split()) in line
        assert "\n" not in line
        assert str(run.store.run_dir) not in line
    # Auch die Halt-Region protokolliert den letzten Protokollfehler.
    (halt,) = [
        row
        for row in run.store.load_events()
        if row["region"] == "halt" and row["event"] == "protocol_error"
    ]
    assert halt["answer_path"] == _errors(run)[-1]["answer_path"]


def test_old_protocol_events_without_details_remain_readable(tmp_path):
    review = MockAnswers(LOCAL, ["falsch", _answer("PASS")])
    run = _runner(tmp_path, {"review": review})
    run.start({}, "implement.preflight")
    rows = run.store.load_events()
    for row in rows:
        row.pop("reason", None)
        row.pop("answer_path", None)
        validate_record(row)
    (run.store.run_dir / "events.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows)
    )
    assert run_history(run.store)[0].startswith("Lauf b: finished")


def test_storage_failure_stops_without_protocol_retry(
    tmp_path,
    monkeypatch,
):
    review = MockAnswers(LOCAL, ["falsch"] * 3)
    run = _runner(tmp_path, {"review": review})

    def fail(_store, _answer):
        raise OSError("Ablage nicht schreibbar")

    monkeypatch.setattr(RunStore, "write_rejected_answer", fail)
    halt = run.start({}, "implement.preflight")
    assert halt["status"] == "stopped"
    assert halt["reason"] == "OSError: Ablage nicht schreibbar"
    assert len(review.prompts) == 1
    assert _errors(run) == []
