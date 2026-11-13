"""Vorlauf-Ereignis aus dem Laufdelta, vor den Prüfbefehlen."""

import json

import pytest

from ki_dev.deltas.command import DeltaCommandError
from ki_dev.deltas.contract import (
    BeadsDelta,
    BeadsIssueChange,
    ChangeMedium,
    VcsRef,
)
from ki_dev.ops.checks import empty
from ki_dev.ops.checks.findings import empty_finding
from ki_dev.ops.checks.options import PreflightOptionError
from ki_dev.ops.checks.preflight import PreflightConfigError
from ki_dev.ops.checks.run import run_checks
from tests.checks_empty_fixtures import git, project
from tests.fake_bd_command import BdScript
from tests.test_step_cli import FULL, _command
from tests.turn_helpers import flow_step


def checks(repo, run_base=None):
    return run_checks(repo, {}, {}, lambda _line: None, run_base)


def test_empty_run_skips_checks_and_corrections(tmp_path):
    base = project(tmp_path)
    outcome = checks(tmp_path, base)
    assert outcome.event == "checks_empty"
    assert outcome.failure == empty_finding()
    assert outcome.report is None
    assert not (tmp_path / "checked").exists()
    assert not (tmp_path / ".local/handoff/preflight").exists()


@pytest.mark.parametrize(
    "change", ["worktree", "index", "commit", "new"],
)
def test_changed_run_passes_checks(tmp_path, change):
    base = project(tmp_path)
    target = "new.txt" if change == "new" else "result.txt"
    (tmp_path / target).write_text("result\n")
    if change in {"index", "commit"}:
        git(tmp_path, "add", target)
    if change == "commit":
        git(tmp_path, "commit", "-q", "-m", "result")
    outcome = checks(tmp_path, base)
    assert outcome.event == "checks_passed"
    assert (tmp_path / "checked").exists()


def test_manual_without_run_base_compares_head(tmp_path):
    project(tmp_path)
    outcome = checks(tmp_path)
    assert outcome.event == "checks_empty"
    assert outcome.run_base == git(tmp_path, "rev-parse", "HEAD")


def test_empty_commit_is_not_a_result(tmp_path):
    base = project(tmp_path)
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "empty")
    assert checks(tmp_path, base).event == "checks_empty"


def test_reverted_run_is_empty_despite_commits(tmp_path):
    base = project(tmp_path)
    (tmp_path / "result.txt").write_text("result\n")
    git(tmp_path, "commit", "-qam", "result")
    git(tmp_path, "revert", "--no-edit", "HEAD")
    assert checks(tmp_path, base).event == "checks_empty"


@pytest.mark.parametrize("changed", [False, True])
def test_beads_delta_counts_as_result(tmp_path, monkeypatch, changed):
    base = project(tmp_path)
    now = VcsRef(ChangeMedium.BEADS, "now")
    monkeypatch.setattr(empty, "capture_beads_ref", lambda _repo: now)
    boundaries = []

    def beads_delta(repo, boundary):
        boundaries.append(boundary)
        issues = (
            (BeadsIssueChange("x-1", "modified"),) if changed else ()
        )
        return BeadsDelta(boundary, issues, "")

    monkeypatch.setattr(empty, "build_beads_delta", beads_delta)
    outcome = checks(tmp_path, {
        "git": {"medium": "git", "value": base},
        "beads": {"medium": "beads", "value": "before"},
    })
    assert outcome.event == (
        "checks_passed" if changed else "checks_empty"
    )
    assert boundaries[0].base.value == "before"
    assert boundaries[0].result == now


def test_delta_failure_is_a_failure_not_empty(tmp_path, monkeypatch):
    base = project(tmp_path)

    def broken(*args):
        raise DeltaCommandError("nicht lesbar")

    monkeypatch.setattr(empty, "build_worktree_git_delta", broken)
    outcome = checks(tmp_path, base)
    assert outcome.event == "checks_failed"
    assert "nicht lesbar" in outcome.failure
    assert not (tmp_path / "checked").exists()


def test_invalid_run_base_is_configuration_error(tmp_path):
    project(tmp_path)
    with pytest.raises(PreflightConfigError, match="run_base"):
        checks(tmp_path, {})


def test_empty_run_still_validates_options_before_returning(tmp_path):
    project(tmp_path)
    with pytest.raises(PreflightOptionError):
        run_checks(tmp_path, {"unknown": ("-x",)}, {}, print)

@pytest.mark.parametrize("has_result", [False, True])
def test_manual_correction_uses_run_base_from_preflight_answer(
    tmp_path, tmp_path_factory, monkeypatch, has_result,
):
    base = project(tmp_path)
    if has_result:
        (tmp_path / "result.txt").write_text("result\n")
        git(tmp_path, "commit", "-qam", "result")
    BdScript(
        tmp_path_factory.mktemp("bd"), stdout=json.dumps([FULL]),
    ).install(monkeypatch)
    (tmp_path / "done.json").write_text(
        '{"feedback": "Ergebnis liegt bereits vor"}'
    )
    (tmp_path / "preflight.json").write_text(json.dumps({
        "event": "checks_passed",
        "facts": ["full_checks"],
        "report": None,
        "finding": None,
        "run_base": base,
    }))
    monkeypatch.chdir(tmp_path)
    result = flow_step(
        "implement_review", "x-1", "implement.correction",
        "implement.correction=done.json",
        "implement.preflight=preflight.json",
    )
    assert result.exit_code == (0 if has_result else 1), result.stderr
    if has_result:
        assert "Zustand implement.review" in result.stdout
        assert "Ergebnis liegt bereits vor" in result.stdout
        assert "- tests: PASS" in result.stdout
        assert empty_finding() not in result.stdout
    else:
        assert "Zustand implement.correction" in result.stdout
        assert empty_finding() in result.stdout



def test_empty_run_does_not_run_a_correction_command(tmp_path):
    base = project(
        tmp_path,
        corrections="[" + _command(
            "repair", "from pathlib import Path; "
            "Path('result.txt').write_text('changed')"
        ) + "]",
    )
    assert checks(tmp_path, base).event == "checks_empty"
    assert (tmp_path / "result.txt").read_text() == "base\n"


@pytest.mark.parametrize("first_event", [
    "checks_passed", "checks_partial", "checks_failed",
])
def test_cli_preserves_first_preflight_base_after_commit(
    tmp_path, tmp_path_factory, monkeypatch, first_event,
):
    from ki_dev.run_store import RunStore

    base = project(tmp_path)
    (tmp_path / "result.txt").write_text("result\n")
    BdScript(
        tmp_path_factory.mktemp("bd"), stdout=json.dumps([FULL]),
    ).install(monkeypatch)
    (tmp_path / "done.json").write_text("{}")
    artifacts = []
    original = RunStore.write_artifact

    def capture(store, operation_id, value):
        original(store, operation_id, value)
        result = value.get("result", {})
        if result.get("event", "").startswith("checks_"):
            artifacts.append(result)

    monkeypatch.setattr(RunStore, "write_artifact", capture)
    monkeypatch.chdir(tmp_path)
    options = []
    if first_event == "checks_partial":
        options = ["--preflight-skip", "tests=nur Doku"]
    elif first_event == "checks_failed":
        (tmp_path / "pyproject.toml").write_text(
            "[tool.ki-dev.handoff.preflight]\nchecks = ["
            + _command("tests", "raise SystemExit(1)") + "]\n"
        )
    first = flow_step(
        "implement_review", "x-1", "implement",
        "implement=done.json", *options,
    )
    assert first.exit_code == (
        1 if first_event == "checks_failed" else 0
    ), first.stderr
    first_preflight, = artifacts
    assert first_preflight["event"] == first_event
    assert first_preflight["run_base"] == base
    (tmp_path / "preflight.json").write_text(
        json.dumps(first_preflight)
    )
    git(tmp_path, "add", "result.txt")
    git(tmp_path, "commit", "-qm", "result")
    if first_event == "checks_failed":
        git(tmp_path, "restore", "pyproject.toml")
    assert git(tmp_path, "diff", base)
    assert not git(tmp_path, "diff", "HEAD")
    second = flow_step(
        "implement_review", "x-1", "implement.correction",
        "implement.correction=done.json",
        "implement.preflight=preflight.json",
    )
    assert second.exit_code == 0, second.stderr
    assert "Zustand implement.review" in second.stdout
    assert empty_finding() not in second.stdout
    assert artifacts[-1]["event"] == "checks_passed"
    assert artifacts[-1]["run_base"] == base


@pytest.mark.parametrize("change", ["none", "worktree", "commit"])
def test_first_handoff_fixes_base_before_manual_writing(
    tmp_path, tmp_path_factory, monkeypatch, change,
):
    base = project(tmp_path)
    BdScript(
        tmp_path_factory.mktemp("bd"), stdout=json.dumps([FULL]),
    ).install(monkeypatch)
    monkeypatch.chdir(tmp_path)
    first = flow_step("implement_review", "x-1", "implement")
    assert first.exit_code == 0, first.stderr
    assert "Zustand implement" in first.stdout
    if change != "none":
        (tmp_path / "result.txt").write_text("result\n")
    if change == "commit":
        git(tmp_path, "commit", "-qam", "result")
        assert not git(tmp_path, "diff", "HEAD")
        assert git(tmp_path, "diff", base)
    (tmp_path / "done.json").write_text("{}")
    result = flow_step(
        "implement_review", "x-1", "implement",
        "implement=done.json",
    )
    if change == "none":
        assert result.exit_code == 1, result.stderr
        assert "Zustand implement.correction" in result.stdout
        assert empty_finding() in result.stdout
    else:
        assert result.exit_code == 0, result.stderr
        assert "Zustand implement.review" in result.stdout
        assert "- tests: PASS" in result.stdout
        assert empty_finding() not in result.stdout


def test_new_initial_handoff_starts_with_a_fresh_manual_base(
    tmp_path, tmp_path_factory, monkeypatch,
):
    project(tmp_path)
    BdScript(
        tmp_path_factory.mktemp("bd"), stdout=json.dumps([FULL]),
    ).install(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "done.json").write_text("{}")
    assert flow_step(
        "implement_review", "x-1", "implement"
    ).exit_code == 0
    (tmp_path / "result.txt").write_text("result\n")
    git(tmp_path, "commit", "-qam", "result")
    assert flow_step(
        "implement_review", "x-1", "implement",
        "implement=done.json",
    ).exit_code == 0
    assert flow_step(
        "implement_review", "x-1", "implement"
    ).exit_code == 0
    empty_result = flow_step(
        "implement_review", "x-1", "implement",
        "implement=done.json",
    )
    assert empty_result.exit_code == 1, empty_result.stderr
    assert "Zustand implement.correction" in empty_result.stdout
    assert empty_finding() in empty_result.stdout
