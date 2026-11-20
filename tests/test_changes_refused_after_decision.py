"""Menschenentscheidungen sind keine abgelehnten Korrekturen."""

import pytest

from ki_dev.runner.protocol import AwaitingAnswer
from tests.test_package_runner import review_runner


def run_events(tmp_path, events):
    pending = iter(events)
    visited = []

    def turns(handoff):
        visited.append(handoff.state)
        try:
            state, event = next(pending)
        except StopIteration as exc:
            raise AwaitingAnswer from exc
        assert handoff.state == state
        update = {}
        if state == "implement.review":
            update["verdict"] = {"event": event, "detail": "Befund"}
        return {"event": event, "update": update}

    run = review_runner(tmp_path, turns)
    return run.start({}), visited


def test_human_decisions_do_not_count_as_refused_corrections(tmp_path):
    result, visited = run_events(tmp_path, [
        ("implement", "done"),
        ("implement.review", "decision"),
        ("implement.decision", "correct"),
        ("implement.correction", "blocked"),
        ("implement.blocked", "correct"),
        ("implement", "done"),
        ("implement.review", "fix"),
    ])
    assert result["status"] == "awaiting_input"
    assert result["state"] == "implement.correction"
    assert visited[-1] == "implement.correction"


@pytest.mark.parametrize(
    "after_decision", [None, "decision", "blocked"]
)
def test_third_fix_still_halts_after_two_corrections(
    tmp_path, after_decision
):
    events = [("implement", "done")]
    if after_decision == "decision":
        events += [
            ("implement.review", "fix"),
            ("implement.correction", "done"),
            ("implement.review", "decision"),
            ("implement.decision", "correct"),
            ("implement.correction", "done"),
        ]
    elif after_decision == "blocked":
        events += [
            ("implement.review", "fix"),
            ("implement.correction", "blocked"),
            ("implement.blocked", "correct"),
            ("implement", "done"),
        ]
    events += [
        ("implement.review", "fix"),
        ("implement.correction", "done"),
        ("implement.review", "fix"),
        ("implement.correction", "done"),
        ("implement.review", "fix"),
    ]
    result, _ = run_events(tmp_path, events)
    assert result["status"] == "paused_interactive"
    assert result["reason"] == "escalation.changes_refused"
