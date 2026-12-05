"""Review-Muster: Korrektur, Entscheidung und Fortsetzung im Lauf."""

import json

import pytest

from tests.checks_empty_fixtures import git, project
from tests.test_package_runner_empty import runner
from tests.test_runner_dispatch import Inbox, _answer
from tests.test_runner_dispatch_budget import Booked, _booked_runner


def test_fake_e2e_changes_then_pass_reaches_finished(tmp_path):
    worker = Booked(["done", "done"])
    reviewer = Booked(["fix", "PASS"])
    run = _booked_runner(
        tmp_path, {"worker": worker, "review": reviewer}
    )
    result = run.start({})

    assert result["status"] == result["state"] == "finished"
    assert result["data"]["rounds"] == 0
    assert len(worker.prompts) == len(reviewer.prompts) == 2
    assert [edge.event for edge in result["path"]] == [
        "PASS", "frozen", "history_finalized", "final_ok",
        "integrated",
    ]
    assert [row["event"] for row in run.store.load_events()
            if row["region"] == "ablauf"] == [
        "hold", "done", "checks_passed", "fix", "done", "checks_passed",
        "PASS", "frozen", "history_finalized", "final_ok", "integrated",
    ]
    assert len(list((run.store.run_dir / "artifacts").iterdir())) == 10


def test_needs_decision_is_bound_and_resumes_same_run(tmp_path):
    worker = Booked(["done", "done"])
    reviewer = Booked(["decision", "PASS"])
    human = Inbox()
    executors = {"worker": worker, "review": reviewer, None: human}
    run = _booked_runner(tmp_path, executors)
    waiting = run.start({})

    assert waiting["status"] == "awaiting_input"
    assert waiting["state"] == "implement.decision"
    assert len(worker.prompts) == len(reviewer.prompts) == 1
    _assert_halt_note(run, waiting)

    human.answers[waiting["attempt"]] = _answer("correct").replace(
        "{attempt}", waiting["attempt"]
    )
    resumed = _booked_runner(tmp_path, executors)
    result = resumed.resume()

    assert resumed.store.run_id == run.store.run_id
    assert result["status"] == "finished"
    assert len(worker.prompts) == len(reviewer.prompts) == 2
    assert result["path"][0].source == "implement.review"
    assert result["path"][0].event == "PASS"


def test_escalation_resume_needs_human_decision_before_recheck(
    tmp_path,
):
    worker = Booked(["done", "done"])
    reviewer = Booked(["fix", "PASS"])
    human = Inbox()
    executors = {"worker": worker, "review": reviewer, None: human}
    run = _booked_runner(tmp_path, executors)
    paused = run.start(
        {"rounds": 1}, limits={"flow": {"changes_rounds": 1}}
    )

    assert paused["status"] == "paused_interactive"
    assert paused["state"] == "implement.review"
    assert paused["reason"] == "escalation.changes_rounds_exhausted"
    _assert_halt_note(run, paused)

    resumed = _booked_runner(tmp_path, executors)
    assert resumed.resume()["status"] == "paused_interactive"
    waiting = resumed.answer()
    assert waiting["status"] == "awaiting_input"
    assert waiting["state"] == "implement.decision"
    assert len(worker.prompts) == len(reviewer.prompts) == 1

    human.answers[waiting["attempt"]] = _answer("correct").replace(
        "{attempt}", waiting["attempt"]
    )
    result = _booked_runner(tmp_path, executors).resume()
    assert result["status"] == "finished"
    assert len(worker.prompts) == len(reviewer.prompts) == 2
    assert [edge.event for edge in result["path"]][:4] == [
        "PASS", "frozen", "history_finalized", "final_ok",
    ]


def _assert_halt_note(run, result):
    notes = list((run.store.run_dir / "handoffs").glob("*.json"))
    assert len(notes) == 1
    note = json.loads(notes[0].read_text())
    assert note["state"] == result["state"]
    assert note["status"] == result["status"]
    assert note["reason"] == result["reason"]


@pytest.mark.parametrize("committed", [False, True])
def test_empty_correction_with_run_result_goes_back_to_review(
    tmp_path, monkeypatch, committed,
):
    base = project(tmp_path)
    monkeypatch.chdir(tmp_path)
    calls, counted = [], []

    def turns(handoff):
        calls.append(handoff.state)
        if handoff.state == "implement":
            (tmp_path / "result.txt").write_text("result\n")
            if committed:
                git(tmp_path, "commit", "-qam", "result")
        elif handoff.state == "implement.review":
            counted.append(
                (handoff.data["rounds"], handoff.data["attempts"])
            )
            event = "fix" if calls.count(handoff.state) == 1 else "PASS"
            return {"event": event, "update": {}}
        return {"event": "done", "update": {
            "feedback": "Ergebnis liegt bereits vor",
        }}

    run = runner(tmp_path, turns)
    result = run.start({"run_base": base})
    assert result["status"] == "finished"
    assert calls == [
        "implement", "implement.review", "implement.correction",
        "implement.review",
    ]
    assert counted == [(0, 1), (1, 2)]
    assert result["data"]["rounds"] == result["data"]["attempts"] == 0
    assert result["data"]["feedback"] == "Ergebnis liegt bereits vor"
    assert result["data"]["finding"] is None
    assert result["data"]["facts"] == ["full_checks"]
    assert (tmp_path / "checked").exists()
