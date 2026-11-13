"""Leeres Ergebnis: Vorlauf steuert Korrektur und Grenzen im Muster."""

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.flow_ops.review import package_ops
from ki_dev.ops.checks.findings import empty_finding
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.events import check_conformance
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.protocol import RUN_DOC, AwaitingAnswer
from ki_dev.step.package import Call
from tests.checks_empty_fixtures import git, project
from tests.finalize_helpers import finalization_catalog


def runner(repo, turns):
    flow = load_flow("implement")
    ops = package_ops(flow)
    return PackageRunner(
        flow,
        BoundOperations(flow.bindings, {
            **ops.catalog(Call(BeadInput())), **finalization_catalog(),
        }),
        RunStore(repo / ".local/runs", "empty"),
        model=ops.model,
        turns=turns,
        flow_limits=ops.flow_limits,
        flow_limits_schema=ops.flow_limits_schema,
    )


def test_write_without_result_enters_counted_correction(
    tmp_path, monkeypatch,
):
    base = project(tmp_path)
    monkeypatch.chdir(tmp_path)
    calls = []

    def turns(handoff):
        calls.append(handoff.state)
        if handoff.state.endswith("correction"):
            assert handoff.data["finding"] == empty_finding()
            edge = handoff.path[-1]
            assert edge.event == "checks_empty"
            assert edge.turn.template == "repair-head"
            raise AwaitingAnswer
        return {"event": "done", "update": {}}

    run = runner(tmp_path, turns)
    result = run.start({"run_base": base})
    assert result["status"] == "awaiting_input"
    assert result["state"] == "implement.correction"
    assert calls == ["implement", "implement.correction"]
    assert result["data"]["rounds"] == 1
    assert result["data"]["attempts"] == 2
    assert result["data"]["facts"] == []
    assert not (tmp_path / "checked").exists()
    assert check_conformance(
        run.flow, run.store.load_events(), RUN_DOC
    ) == []


@pytest.mark.parametrize(
    ("limits", "reason", "rounds", "attempts"),
    [
        ({"changes_rounds": 2}, "changes_rounds_exhausted", 2, 3),
        ({"worker_attempts": 2}, "worker_attempts_exhausted", 1, 2),
        (
            {"changes_rounds": 1, "worker_attempts": 2},
            "changes_rounds_exhausted", 1, 2,
        ),
    ],
)
def test_empty_run_escalates_at_limits(
    tmp_path, monkeypatch, limits, reason, rounds, attempts,
):
    base = project(tmp_path)
    monkeypatch.chdir(tmp_path)
    calls = []

    def turns(handoff):
        calls.append(handoff.state)
        return {"event": "done", "update": {}}

    run = runner(tmp_path, turns)
    result = run.start({"run_base": base}, limits={"flow": limits})
    assert result["status"] == "paused_interactive"
    assert result["reason"] == f"escalation.{reason}"
    assert result["state"] == "implement.preflight"
    assert result["data"]["rounds"] == rounds
    assert result["data"]["attempts"] == attempts
    assert calls == ["implement", *["implement.correction"] * rounds]
    assert runner(tmp_path, turns).resume()["data"] == result["data"]
    assert len(calls) == attempts


@pytest.mark.parametrize("committed", [False, True])
def test_empty_correction_with_run_result_goes_back_to_review(
    tmp_path, monkeypatch, committed,
):
    base = project(tmp_path)
    monkeypatch.chdir(tmp_path)
    calls = []

    def turns(handoff):
        calls.append(handoff.state)
        if handoff.state == "implement":
            (tmp_path / "result.txt").write_text("result\n")
            if committed:
                git(tmp_path, "commit", "-qam", "result")
        elif handoff.state == "implement.review":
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
    assert result["data"]["rounds"] == 1
    assert result["data"]["attempts"] == 2
    assert result["data"]["feedback"] == "Ergebnis liegt bereits vor"
    assert result["data"]["finding"] is None
    assert result["data"]["facts"] == ["full_checks"]
    assert (tmp_path / "checked").exists()


def test_resume_preserves_run_base_before_empty_correction(
    tmp_path, monkeypatch,
):
    base = project(tmp_path)
    monkeypatch.chdir(tmp_path)
    calls = []
    waiting = True

    def turns(handoff):
        calls.append(handoff.state)
        if handoff.state == "implement":
            (tmp_path / "result.txt").write_text("result\n")
            git(tmp_path, "commit", "-qam", "result")
        elif handoff.state == "implement.review":
            event = "fix" if calls.count(handoff.state) == 1 else "PASS"
            return {"event": event, "update": {}}
        elif waiting:
            raise AwaitingAnswer
        return {"event": "done", "update": {}}

    first = runner(tmp_path, turns).start({"run_base": base})
    assert first["state"] == "implement.correction"
    assert first["status"] == "awaiting_input"
    waiting = False
    result = runner(tmp_path, turns).resume()
    assert result["status"] == "finished"
    assert result["data"]["run_base"] == base
    assert result["data"]["rounds"] == 1
    assert calls[-1] == "implement.review"


def test_correction_after_empty_run_produces_reviewable_result(
    tmp_path, monkeypatch,
):
    base = project(tmp_path)
    monkeypatch.chdir(tmp_path)
    calls = []

    def turns(handoff):
        calls.append(handoff.state)
        if handoff.state == "implement.correction":
            assert handoff.data["finding"] == empty_finding()
            (tmp_path / "result.txt").write_text("result\n")
        elif handoff.state == "implement.review":
            assert handoff.data["finding"] is None
            return {"event": "PASS", "update": {}}
        return {"event": "done", "update": {}}

    result = runner(tmp_path, turns).start({"run_base": base})
    assert result["status"] == "finished"
    assert calls == [
        "implement", "implement.correction", "implement.review",
    ]
    assert result["data"]["rounds"] == 1
    assert result["data"]["attempts"] == 2
    assert result["data"]["facts"] == ["full_checks"]


def test_resume_keeps_implicitly_captured_base_after_commit(
    tmp_path, monkeypatch,
):
    base = project(tmp_path)
    monkeypatch.chdir(tmp_path)
    waiting = True
    reviews = 0

    def turns(handoff):
        nonlocal reviews
        if handoff.state == "implement":
            (tmp_path / "result.txt").write_text("result\n")
        elif handoff.state == "implement.review":
            reviews += 1
            assert handoff.data["run_base"] == base
            if reviews == 1:
                git(tmp_path, "commit", "-qam", "result")
                return {"event": "fix", "update": {}}
            return {"event": "PASS", "update": {}}
        elif waiting:
            raise AwaitingAnswer
        return {"event": "done", "update": {}}

    first = runner(tmp_path, turns).start({})
    assert first["status"] == "awaiting_input"
    assert first["state"] == "implement.correction"
    assert first["data"]["run_base"] == base
    assert not git(tmp_path, "diff", "HEAD")
    assert git(tmp_path, "diff", base)
    waiting = False
    result = runner(tmp_path, turns).resume()
    assert result["status"] == "finished"
    assert result["data"]["run_base"] == base
    assert result["data"]["rounds"] == 1
    assert reviews == 2


@pytest.mark.parametrize("pause_before_write", [False, True])
def test_run_base_is_persisted_before_worker_commits(
    tmp_path, monkeypatch, pause_before_write,
):
    base = project(tmp_path)
    monkeypatch.chdir(tmp_path)
    waiting = pause_before_write
    calls = []

    def turns(handoff):
        calls.append(handoff.state)
        assert handoff.data["run_base"] == base
        if handoff.state == "implement":
            if waiting:
                raise AwaitingAnswer
            (tmp_path / "result.txt").write_text("result\n")
            git(tmp_path, "commit", "-qam", "result")
            return {"event": "done", "update": {}}
        assert handoff.state == "implement.review"
        return {"event": "PASS", "update": {}}

    run = runner(tmp_path, turns)
    result = run.start({})
    if pause_before_write:
        assert result["status"] == "awaiting_input"
        assert run.store.load_record()["data"]["run_base"] == base
        waiting = False
        result = runner(tmp_path, turns).resume()
    assert result["status"] == "finished"
    assert result["data"]["run_base"] == base
    assert result["data"]["rounds"] == 0
    assert "implement.correction" not in calls
    assert not git(tmp_path, "diff", "HEAD")
    assert git(tmp_path, "diff", base)


@pytest.mark.parametrize("changed", [False, True])
def test_start_captures_beads_base_before_worker(
    tmp_path, monkeypatch, changed,
):
    from ki_dev.deltas.contract import (
        BeadsDelta,
        BeadsIssueChange,
        ChangeMedium,
        VcsRef,
    )
    from ki_dev.ops.checks import empty

    base = project(tmp_path)
    (tmp_path / ".beads").mkdir()
    monkeypatch.chdir(tmp_path)
    beads_ref = "before"
    boundaries = []
    monkeypatch.setattr(
        empty, "capture_beads_ref",
        lambda _repo: VcsRef(ChangeMedium.BEADS, beads_ref),
    )

    def delta(repo, boundary):
        boundaries.append(boundary)
        issues = (
            (BeadsIssueChange("x-1", "modified"),) if changed else ()
        )
        return BeadsDelta(boundary, issues, "")

    monkeypatch.setattr(empty, "build_beads_delta", delta)

    def turns(handoff):
        nonlocal beads_ref
        assert handoff.data["run_base"] == {
            "git": base, "beads": "before",
        }
        if handoff.state == "implement":
            beads_ref = "after" if changed else "before"
            return {"event": "done", "update": {}}
        if changed:
            assert handoff.state == "implement.review"
            return {"event": "PASS", "update": {}}
        assert handoff.state == "implement.correction"
        raise AwaitingAnswer

    result = runner(tmp_path, turns).start({})
    assert result["status"] == (
        "finished" if changed else "awaiting_input"
    )
    assert boundaries[0].base.value == "before"
    assert boundaries[0].result.value == beads_ref
