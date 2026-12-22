"""Prüfstufe final: je Runde nur round-Prüfungen, alle Prüfungen erst
im Schlussvorlauf nach einem Review-PASS."""

import json
import sys

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.flow_ops.review.answers import _facts
from ki_dev.ops.checks import preflight
from ki_dev.ops.checks.preflight_config import (
    CommandResult,
    CommandSpec,
    PreflightConfig,
)
from ki_dev.ops.context.blocks import next_step_lines
from tests import test_decision_approve as decision_approve
from tests import test_finalize_target_drift as target_drift
from tests.inbox_review import review_handoffs, review_via_inbox
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import continued, store

FINAL_TEST = (
    '[[tests]]\nname="suite"\n'
    f'argv=[{json.dumps(sys.executable)}, "-c", "print(3)"]\n'
    'stage="final"\n'
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _profile(tmp_path, project, *, review_count):
    return _with_final(
        profile(tmp_path, project, review_count=review_count)
    )


def _commands(monkeypatch, *, failing_runs=()):
    """Zeichnet je Befehl den Namen auf; ``failing_runs`` nennt die
    wievielten Aufrufe von suite rot enden."""
    names = []

    def check(_root, spec):
        names.append(spec.name)
        red = (
            spec.name == "suite"
            and names.count("suite") in failing_runs
        )
        return CommandResult(
            spec.name, spec.argv, "fail" if red else "pass",
            1 if red else 0, "suite rot" if red else "ok", False,
            added=spec.added,
        )

    monkeypatch.setattr(preflight, "_run_command", check)
    return names


def _start(tmp_path, path):
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "r7")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def _history(tmp_path):
    result = invoke(tmp_path, "history", "r7")
    assert result.exit_code == 0, result.output
    return result.output


def _review_prompts(calls):
    return [c.prompt for c in calls if "PRUEFBERICHT" in c.prompt]


def test_round_defers_final_and_pass_runs_final_checks(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    names = _commands(monkeypatch)
    document = _start(tmp_path, _profile(tmp_path, project,
                                         review_count=1))
    assert document["status"] == "finished"
    # Runde 1 nur round, Schlussvorlauf beide Stufen.
    assert names == ["profile-unit", "profile-unit", "suite"]
    review, = _review_prompts(calls)
    deferred = "- suite: DEFERRED zurückgestellt bis zum Schlussvorlauf"
    assert deferred in review
    assert "ZURÜCKGESTELLT" in review
    assert "TEILLAUF" not in review
    history = _history(tmp_path)
    assert "suite zurückgestellt" in history
    assert "suite bestanden" in history


def test_red_final_checks_go_to_correction_and_rerun_after_pass(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    names = _commands(monkeypatch, failing_runs=(1,))
    document = _start(tmp_path, _profile(tmp_path, project,
                                         review_count=2))
    assert document["status"] == "finished"
    assert names == [
        "profile-unit", "profile-unit", "suite",  # Schlussvorlauf rot
        "profile-unit", "profile-unit", "suite",  # zweiter Schluss
    ]
    correction = calls[2].prompt
    assert "suite rot" in correction
    # Kein freeze nach dem roten Schlussvorlauf: erst Korrektur,
    # erneuter Vorlauf und PASS, dann der zweite Schlussvorlauf.
    history = _history(tmp_path)
    red = history.index("suite fehlgeschlagen")
    assert history.count("frozen") == 1
    assert red < history.index("Umsetzer  done", red) < (
        history.index("Review    PASS", red)
    ) < history.index("suite bestanden") < history.index("frozen")


def test_without_stage_pass_goes_straight_to_freeze(
    tmp_path, project, monkeypatch
):
    writing_mock(monkeypatch)
    names = _commands(monkeypatch)
    document = _start(tmp_path, profile(tmp_path, project))
    assert document["status"] == "finished"
    assert names == ["profile-unit"]
    assert "zurückgestellt" not in _history(tmp_path)
    assert "implement.final_checks" in load_flow("implement").states


def test_review_next_steps_name_final_checks_only_when_deferred(
    tmp_path, project, monkeypatch
):
    flow = load_flow("implement")
    deferred = next_step_lines(
        flow, "implement.review", "x-1", ("PASS",),
        frozenset({"checks_deferred"}),
    )
    full = next_step_lines(
        flow, "implement.review", "x-1", ("PASS",),
        frozenset({"full_checks"}),
    )
    assert [line.split(":")[0] for line in deferred[1:]] == [
        "- PASS → implement.final_checks",
    ]
    assert [line.split(":")[0] for line in full[1:]] == [
        "- PASS → implement.freeze",
    ]
    # Im Lauf: die Review-Übergabe nennt den Schlussvorlauf.
    writing_mock(monkeypatch)
    _commands(monkeypatch)
    path = _profile(tmp_path, project, review_count=1)
    review_via_inbox(path)
    _start(tmp_path, path)
    review, = review_handoffs(tmp_path)
    assert "- PASS → implement.final_checks:" in review
    assert "- PASS → implement.freeze:" not in review


def test_without_stage_review_next_steps_name_freeze(
    tmp_path, project, monkeypatch
):
    writing_mock(monkeypatch)
    _commands(monkeypatch)
    path = profile(tmp_path, project)
    review_via_inbox(path)
    _start(tmp_path, path)
    review, = review_handoffs(tmp_path)
    assert "- PASS → implement.freeze:" in review
    assert "final_checks" not in review


def test_skipped_final_check_is_partial_not_deferred(tmp_path):
    """Ausgelassene final-Prüfung: Teillauf ohne PASS."""
    config = PreflightConfig((), (
        CommandSpec("unit", ("true",), 10.0),
        CommandSpec("suite", ("true",), 10.0, skip_reason="langsam",
                    stage="final"),
    ))
    names = []

    def check(_root, spec):
        names.append(spec.name)
        return CommandResult(spec.name, spec.argv, "pass", 0, "ok",
                             False)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(preflight, "_run_command", check)
        report = preflight.run_preflight(
            config, tmp_path, parallel=1)
    assert names == ["unit"]
    assert [item.status for item in report.commands] == [
        "pass", "skipped",
    ]
    assert report.partial
    assert report.deferred == ()
    assert _facts("checks_passed", report) == []


def test_reverify_runs_final_checks_before_freeze(
    tmp_path, project, monkeypatch
):
    """Nach dem Neuaufsetzen laufen round- und final-Prüfungen."""
    monkeypatch.setattr(
        target_drift, "profile",
        lambda tmp, proj: _profile(tmp, proj, review_count=1),
    )
    names = _commands(monkeypatch)
    target_drift.drifted_run(
        tmp_path, project, monkeypatch, {"fremd.txt": "Fremd\n"},
    )
    names.clear()
    _, document = continued(
        tmp_path, "--answer", target_drift.REVERIFY,
    )
    assert document["state"] == "finished"
    assert names == ["profile-unit", "suite"]
    events = _events(tmp_path)
    assert events[events.index("reverify"):] == [
        "reverify", "rebased", "checks_passed", "frozen",
        "history_finalized", "final_ok", "integrated",
    ]


def test_approve_with_deferred_checks_runs_final_checks_first(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(
        decision_approve, "profile",
        lambda tmp, proj, *, review: _with_final(
            profile(tmp, proj, review=review)
        ),
    )
    names = _commands(monkeypatch)
    decision_approve.decided_run(tmp_path, project, monkeypatch)
    assert names == ["profile-unit"]
    status = json.loads(invoke(tmp_path, "status", "r7").stdout)
    assert status["answers"].count("approve") == 1
    assert sum("approve" in c for c in status["commands"]) == 1
    hint = next_step_lines(
        load_flow("implement"), "implement.decision", "x-1",
        ("approve",), frozenset({"checks_deferred"}),
    )
    assert hint[1].startswith("- approve → implement.final_checks:")
    _, document = continued(
        tmp_path, "--answer", decision_approve.APPROVE,
    )
    assert document["state"] == "finished"
    assert names == ["profile-unit", "profile-unit", "suite"]
    events = _events(tmp_path)
    assert events[events.index("approve"):] == [
        "approve", "checks_passed", "frozen", "history_finalized",
        "final_ok", "integrated",
    ]


def _with_final(path):
    path.write_text(path.read_text() + FINAL_TEST)
    return path


def _events(tmp_path):
    return [row["event"] for row in store(tmp_path).load_events()
            if row["region"] == "ablauf"]
