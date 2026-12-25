"""Exit-Code bei ungültiger Bead-Eingabe."""

import json
from dataclasses import replace

import pytest
from typer.testing import CliRunner

from ki_dev.flow.model import load_flow
from ki_dev.handoff.turn import PROFILE_REMEDY, PYPROJECT_REMEDY
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.runner import cli
from tests.test_investigate_flow import project as project
from tests.test_runner_cli_package import profile, writing_mock

ISSUE = BeadInput(
    id="x-1", title="Untersuchung", description="Frage",
    design="Lesen", acceptance_criteria="1. Ergebnis mit Fundstelle",
    source_refs=["evidence.txt:1"],
)


def _invoke(tmp_path, *args, flow="investigate"):
    app = cli.commands(load_flow(flow), tmp_path / "flow.toml")
    return CliRunner().invoke(
        app, [*args, "--runs-dir", str(tmp_path / "runs")]
    )


def _issue(monkeypatch, issue):
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)


def _start(tmp_path, path, flow="investigate"):
    return _invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "r1", flow=flow,
    )


def _remedies(reason):
    remedies = (PROFILE_REMEDY, PYPROJECT_REMEDY)
    return [text for text in remedies if text in reason]


def _assert_rejected(result):
    assert result.exit_code == 2, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    assert "source_refs" in document["reason"]
    assert not _remedies(document["reason"])


def test_start_and_resume_without_source_refs_exit_2(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    _issue(monkeypatch, replace(ISSUE, source_refs=None))
    _assert_rejected(_start(tmp_path, profile(tmp_path, project)))
    _assert_rejected(_invoke(tmp_path, "resume", "r1"))
    assert not calls


def test_criteria_without_error_marker_exit_2(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    _issue(
        monkeypatch, replace(ISSUE, acceptance_criteria="1. Ergebnis")
    )
    result = _start(
        tmp_path, profile(tmp_path, project), flow="implement"
    )
    assert result.exit_code == 2, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    assert "kein Kriterium mit [error]" in document["reason"]
    assert not _remedies(document["reason"])
    assert not calls


def test_empty_description_exits_2_before_run(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    _issue(monkeypatch, replace(ISSUE, description=""))
    result = _start(tmp_path, profile(tmp_path, project))
    assert result.exit_code == 2, result.output
    assert (
        "Vorgang x-1: description fehlt oder ist leer. "
        "Abhilfe: bd update x-1 --description=TEXT"
    ) in result.output
    assert not calls


@pytest.mark.parametrize(
    ("executor", "status"),
    [("inbox", "awaiting_input"), ("mock", "finished")],
)
def test_other_results_keep_exit_0(
    tmp_path, project, monkeypatch, executor, status
):
    _issue(monkeypatch, ISSUE)
    review = {"event": "PASS", "detail": "", "requirement_ref": None}
    answers = [json.dumps({"feedback": "Beleg ".ljust(2000, "a")})]
    path = tmp_path / "investigation.toml"
    path.write_text(
        f"workdir = {json.dumps(str(project))}\n"
        'access_profile = "read"\n'
        '[worker]\nexecutor = "mock"\n'
        f"answers = {json.dumps(answers)}\n"
        '[review]\nexecutor = "mock"\n'
        f"answers = {json.dumps([json.dumps(review)])}\n"
        "[finalization]\n"
        f"target_workdir = {json.dumps(str(project))}\n"
        'target_ref = "HEAD"\ncommit_message = "Untersuchung"\n',
        encoding="utf-8",
    )
    adapter = ["--adapter", "inbox"] if executor == "inbox" else []
    result = _invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "r1", *adapter,
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == status
