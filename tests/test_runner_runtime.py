"""Fehlergrenzen des PackageRunner mit gebuchten Aufrufen."""

import json

import pytest

from tests.test_runner_dispatch_budget import Booked, _booked_runner


class InvalidReview(Booked):
    def ask(self, request):
        super().ask(request)
        return "kein JSON"


@pytest.mark.parametrize("limit", [1, 2])
def test_protocol_attempts_are_bounded(tmp_path, limit):
    worker = Booked(["done"])
    reviewer = InvalidReview(["PASS"] * limit)
    run = _booked_runner(
        tmp_path, {"worker": worker, "review": reviewer}
    )
    result = run.start(
        {}, limits={"run": {"protocol_attempts": limit}}
    )

    assert result["status"] == "stopped"
    assert result["state"] == "implement.review"
    assert result["reason"] == (
        f"Protokollfehler ({limit}/{limit}): JSONDecodeError: "
        "Expecting value: line 1 column 1 (char 0)"
    )
    assert len(worker.prompts) == 1
    assert len(reviewer.prompts) == limit
    assert run.store.load_record()["pending"][
        "protocol_attempt"
    ] == limit
    _assert_halt_note(run, result)


@pytest.mark.parametrize("limit", [1, 2])
def test_process_retries_are_bounded(tmp_path, limit):
    worker = Booked(error=OSError("Prozessfehler"))
    reviewer = Booked(["PASS"])
    run = _booked_runner(
        tmp_path, {"worker": worker, "review": reviewer}
    )
    result = run.start(
        {}, limits={"run": {"process_retries": limit}}
    )

    assert result["status"] == "stopped"
    assert result["state"] == "implement"
    assert result["reason"] == (
        f"Prozessfehler ({limit}/{limit}): OSError: Prozessfehler"
    )
    assert len(worker.prompts) == limit
    assert reviewer.prompts == []
    assert run.store.load_record()["pending"]["process_retry"] == limit
    _assert_halt_note(run, result)


def _assert_halt_note(run, result):
    notes = list((run.store.run_dir / "handoffs").glob("*.json"))
    assert len(notes) == 1
    note = json.loads(notes[0].read_text())
    assert note["state"] == result["state"]
    assert note["status"] == result["status"]
    assert note["reason"] == result["reason"]
