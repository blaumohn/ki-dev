"""Schreibhindernis, Protokollfehler und Fortsetzung über die CLI."""

import json
from pathlib import Path

import pytest

from tests.test_review_gate_cli import _implement, _target_ref

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)

REASON = "Vorgaben widersprechen sich; Entscheidung erforderlich."
BLOCKED = json.dumps({"event": "blocked", "feedback": REASON})


@pytest.mark.parametrize("worker_changes", [False, True])
def test_worker_halt_persists_reason_without_followup(
    sandbox, worker_changes,
):
    # blocked hält auch nach einer Dateiänderung an; die alten
    # Outcomes needs_decision/escalate werden nicht mehr ausgewertet.
    run = _implement(
        sandbox, "+", worker_answer=BLOCKED,
        worker_changes=worker_changes,
    )
    assert run["result"]["status"] == "awaiting_input"
    assert run["result"]["state"] == "implement.blocked"
    assert run["before"] == run["after"]
    assert run["checks"] == []
    assert not run["test_marker"].exists()
    events = {event["event"] for event in run["events"]}
    assert "blocked" in events
    assert not events.intersection({"done", "PASS", "checks_passed"})
    record = json.loads((run["run"] / "record.json").read_text())
    assert record["data"]["feedback"] == REASON
    assert record["data"]["rounds"] == 0
    handoffs = list((run["run"] / "handoffs").glob("*.json"))
    assert any(json.loads(p.read_text())["state"] == "implement.blocked"
               for p in handoffs)
    human_inputs = list((run["run"] / "inbox").glob("*human*.input.md"))
    assert len(human_inputs) == 1
    assert REASON in human_inputs[0].read_text()

    status = _command(sandbox, run, "status", "r")
    assert json.loads(status) == run["result"]


def test_history_names_worker_question_in_full_before_halt(sandbox):
    run = _implement(
        sandbox, "+", worker_answer=BLOCKED, worker_changes=False,
    )
    history = _command(sandbox, run, "history", "r")
    assert f"blocked: {REASON}" in " ".join(history.split())
    assert all(len(line) <= 78 for line in history.splitlines())
    assert "Halt" in history

    _command(sandbox, run, "resume", "r", "--answer",
             CORRECT)
    (run["work"] / "MOCK.md").write_text("Änderung nach Antwort\n")
    finished = _resume(sandbox, run, answer="{}")
    assert finished["status"] == "finished"
    history = _command(sandbox, run, "history", "r")
    for text in ("Mensch", "correct", "Review", "PASS"):
        assert text in history


def test_completed_worker_still_runs_checks_review_and_integration(
    sandbox,
):
    run = _implement(sandbox, "+", worker_answer="{}")
    assert run["result"]["status"] == "finished"
    assert run["before"] != run["after"]
    assert [check["status"] for check in run["checks"]] == ["pass"]
    assert any(event["event"] == "PASS" for event in run["events"])


@pytest.mark.parametrize(
    "answer", ['{"event":"unknown"}', '{"event":"blocked"}'],
)
def test_invalid_worker_protocol_does_not_become_decision_or_success(
    sandbox, answer,
):
    # Die abgewiesene Antwort wird nicht erneut gelesen: der zweite
    # Versuch geht mit der Meldung an den Boten und wartet.
    run = _implement(sandbox, "+", worker_answer=answer)
    assert run["result"]["status"] == "awaiting_input"
    assert run["result"]["state"] == "implement"
    inputs = [
        path.read_text()
        for path in (run["run"] / "inbox").glob("*.input.md")
    ]
    assert len(inputs) == 2
    [retry] = [text for text in inputs if "Protokollfehler: " in text]
    assert "Schreibantwort ungültig" in retry
    assert run["before"] == run["after"]
    assert run["checks"] == []
    assert not run["test_marker"].exists()
    assert sum(event["event"] == "protocol_error"
               and event["region"] == "operation"
               for event in run["events"]) == 1


def test_worker_halt_resumes_at_worker_not_reviewer(sandbox):
    run = _implement(
        sandbox, "+", worker_answer=BLOCKED, worker_changes=False,
    )
    resumed = _resume(sandbox, run, decision=CORRECT)
    assert resumed["status"] == "awaiting_input"
    assert resumed["state"] == "implement"
    assert not any(e["event"] == "PASS" for e in _events(run["run"]))
    inputs = sorted((run["run"] / "inbox").glob("*worker*.input.md"))
    assert len(inputs) == 2
    assert CORRECT not in inputs[1].read_text()
    assert "| Weiter mit Variante B" in inputs[1].read_text()
    (run["work"] / "MOCK.md").write_text("Änderung des Workers\n")
    finished = _resume(sandbox, run, answer="{}")
    assert finished["status"] == "finished"
    names = [event["event"] for event in _events(run["run"])]
    assert names.index("blocked") < names.index("done") < names.index(
        "PASS"
    )
    assert _target_ref(sandbox) != run["before"]


def _command(sandbox, run, *args):
    outcome = sandbox.run(
        ["ki-dev", "-f", "implement", *args, "--runs-dir",
         run["run"].parent], cwd=run["work"],
    )
    assert outcome.code == 0, outcome.stderr
    return outcome.stdout


def _resume(sandbox, run, *, decision=None, answer=None):
    if answer is not None:
        inputs = sorted((run["run"] / "inbox").glob("*.input.md"))
        ask = inputs[-1]
        reply = ask.name.replace(".input.", ".answer.")
        ask.with_name(reply).write_text(answer)
    options = [] if decision is None else ["--answer", decision]
    return json.loads(_command(sandbox, run, "resume", "r", *options))


def _events(run: Path) -> list[dict]:
    return [json.loads(line)
            for line in (run / "events.jsonl").read_text().splitlines()]
