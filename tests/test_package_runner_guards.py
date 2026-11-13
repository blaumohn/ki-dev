"""Review-Schutzregeln zählen Urteile vor dem nächsten Bau."""

import json

import pytest

from ki_dev.runner.events import check_conformance
from ki_dev.runner.protocol import RUN_DOC, AwaitingAnswer
from tests.test_package_runner import review_runner


@pytest.mark.parametrize(
    ("refs", "limits", "cause"),
    [
        (["AC2"] * 3, {}, "stagnation"),
        (["AC2", "AC3", "AC2"], {}, None),
        (["AC2"] * 3, {
            "max_failed_corrections": 2, "changes_rounds": 2,
        }, "changes_refused"),
        ([None] * 3, {}, None),
        ([""] * 3, {}, None),
    ],
)
def test_third_fix_selects_first_matching_guard(
    tmp_path, refs, limits, cause
):
    reviews = []
    writes = []

    def turns(handoff):
        if handoff.state == "implement.review":
            if len(reviews) == len(refs):
                raise AwaitingAnswer
            ref = refs[len(reviews)]
            reviews.append(ref)
            return {"event": "fix", "update": {"verdict": {
                "event": "fix", "requirement_ref": ref,
                "detail": "Befund",
            }}}
        writes.append(handoff.state)
        return {"event": "done", "update": {}}

    run = review_runner(tmp_path, turns)
    result = run.start({}, limits={"flow": {
        "max_failed_corrections": 10, **limits,
    }})
    assert reviews == refs
    if cause is None:
        assert result["status"] == "awaiting_input"
        assert len(writes) == 4
        assert "escalation_detail" not in result["data"]
    else:
        assert result["status"] == "paused_interactive"
        assert result["reason"] == f"escalation.{cause}"
        assert len(writes) == 3
        assert result["data"]["rounds"] == 2
        assert result["data"]["fix_refs"] == refs
        detail = result["data"]["escalation_detail"]
        if cause == "stagnation":
            assert detail == (
                "Stillstand: AC2 bleibt seit 3 Korrekturrunden "
                "in Folge verletzt; Ursache/Lösungsansatz vor "
                "weiterem Bau klären."
            )
        else:
            assert detail == (
                "Korrekturen wiederholt abgelehnt; "
                "Ursache/Lösungsansatz vor weiterem Bau klären. "
                "Befund"
            )
        note, = (run.store.run_dir / "handoffs").glob("*.json")
        assert json.loads(note.read_text())["escalation_detail"] == (
            detail
        )
        assert review_runner(tmp_path, turns).resume()["data"] == (
            result["data"]
        )
    assert not check_conformance(
        run.flow, run.store.load_events(), RUN_DOC
    )


@pytest.mark.parametrize("event", ["PASS", "source", "decision"])
def test_other_verdict_resets_streak(tmp_path, event):
    def turns(handoff):
        if handoff.state != "implement.review":
            raise AwaitingAnswer
        return {"event": event, "update": {"verdict": {
            "event": event, "requirement_ref": "AC2",
        }}}

    run = review_runner(tmp_path, turns)
    result = run.start({
        "fix_refs": ["AC2", "AC2"],
        "facts": ["full_checks"],
        "escalation_detail": "alter Halt",
    }, at="implement.review")
    assert result["data"]["fix_refs"] == []
    assert "escalation_detail" not in result["data"]
    assert result["status"] != "paused_interactive"


def test_streak_survives_resume_and_includes_current_fix(tmp_path):
    count = 0

    def turns(handoff):
        nonlocal count
        if handoff.state != "implement.review":
            return {"event": "done", "update": {}}
        count += 1
        if count == 3:
            raise AwaitingAnswer
        return {"event": "fix", "update": {"verdict": {
            "event": "fix", "requirement_ref": "AC2",
        }}}

    run = review_runner(tmp_path, turns)
    first = run.start({}, limits={"flow": {
        "max_failed_corrections": 10,
    }})
    assert first["status"] == "awaiting_input"
    assert first["data"]["fix_refs"] == ["AC2", "AC2"]
    result = review_runner(tmp_path, turns).resume()
    assert result["reason"] == "escalation.stagnation"
    assert result["data"]["fix_refs"] == ["AC2"] * 3
