"""Start prüft: jeder Befehl in den Kriterien hat einen Prüfeintrag."""

import json
import shutil
import sys

import pytest
from typer.testing import CliRunner

from ki_dev.flow.model import load_flow
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.runner import cli
from tests import test_runner_cli_package as base
from tests.guideline_fixtures import (
    REPO,
    SOURCES,
    write_guideline_config,
)
from tests.handoff_fixtures import _preflight_project
from tests.test_runner_cli_package import invoke, profile, writing_mock

runner = CliRunner()
NO_ERROR = "[error] entfällt: kein"
project = base.project


def _issue(monkeypatch, *criteria, refs=None):
    text = "\n".join(
        f"{index}. {line}" for index, line in enumerate(criteria, 1)
    )
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: BeadInput(
            id="x-1", title="Auftrag", description="Beschreibung",
            design="Design", acceptance_criteria=text,
            source_refs=refs,
        ),
    )


def _real_guidelines(root):
    """Echte Leitlinien: die Testquellen kennen investigate nicht."""
    write_guideline_config(root)
    for source in SOURCES:
        target = root / source.path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / source.path, target)


def _start(tmp_path, project):
    path = profile(tmp_path, project)
    return invoke(tmp_path, "start", "x-1", "--profile", str(path),
                  "--run-id", "r1")


def test_missing_entry_stops_before_first_agent_call(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    _issue(monkeypatch, "`sh -n x.sh` ist grün", NO_ERROR)
    result = _start(tmp_path, project)
    document = json.loads(result.stdout)
    assert document["status"] == "stopped", result.output
    assert not calls
    assert "Kriterium 1" in document["reason"]
    assert "sh -n x.sh" in document["reason"]


def test_matching_entry_runs_as_before(tmp_path, project, monkeypatch):
    writing_mock(monkeypatch)
    _issue(
        monkeypatch, f"`{sys.executable} -c print(2)` ist grün",
        "[error] F",
    )
    result = _start(tmp_path, project)
    status = json.loads(result.stdout)["status"]
    assert status == "finished", result.output


def test_each_missing_command_is_named(tmp_path, project, monkeypatch):
    calls = writing_mock(monkeypatch)
    _issue(
        monkeypatch,
        "`sh -n a.sh` und `sh -n b.sh` sind grün",
        NO_ERROR,
    )
    document = json.loads(_start(tmp_path, project).stdout)
    assert not calls
    findings = document["reason"].removeprefix(
        "BeadInputInvalidError: "
    ).split("; ")
    assert findings == [
        "Kriterium 1: `sh -n a.sh` ohne [[tests]]-Eintrag",
        "Kriterium 1: `sh -n b.sh` ohne [[tests]]-Eintrag",
    ]


def test_resume_does_not_recheck_criteria(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    _issue(monkeypatch, "`sh -n x.sh` ist grün", NO_ERROR)
    document = json.loads(_start(tmp_path, project).stdout)
    assert document["status"] == "stopped"
    assert not calls
    result = invoke(tmp_path, "resume", "r1")
    assert calls, result.output


def test_investigate_start_without_tests_calls_agent(
    tmp_path, monkeypatch
):
    project = tmp_path / "work"
    project.mkdir()
    _preflight_project(project, checks="[]")
    _real_guidelines(project)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    calls = writing_mock(monkeypatch)
    _issue(
        monkeypatch, "`sh -n x.sh` ist grün", NO_ERROR,
        refs=["a.md#L1-L2"],
    )
    (project / "pyproject.toml").write_text("")
    path = profile(tmp_path, project)
    path.write_text(
        path.read_text().split("[[tests]]")[0]
    )
    app = cli.commands(load_flow("investigate"), tmp_path / "flow.toml")
    result = runner.invoke(app, [
        "start", "x-1", "--profile", str(path), "--run-id", "r2",
        "--runs-dir", str(tmp_path / "runs"),
    ])
    assert calls, result.output


def _without_profile_tests(tmp_path, project):
    path = profile(tmp_path, project)
    path.write_text(path.read_text().split("[[tests]]")[0])
    return path


def _start_with(tmp_path, project, pyproject):
    (project / "pyproject.toml").write_text(pyproject)
    path = _without_profile_tests(tmp_path, project)
    return invoke(tmp_path, "start", "x-1", "--profile", str(path),
                  "--run-id", "r3")


def test_missing_project_table_stops_before_first_agent_call(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    _issue(monkeypatch, "`sh -n x.sh` ist grün", NO_ERROR)
    result = _start_with(tmp_path, project, "")
    document = json.loads(result.stdout)
    assert document["status"] == "stopped", result.output
    assert result.exit_code == 2
    assert "tool.ki-dev.handoff.preflight fehlt" in document["reason"]
    assert not calls


@pytest.mark.parametrize("checks", ["7", "[]"])
def test_invalid_project_table_stays_an_error(
    tmp_path, project, monkeypatch, checks,
):
    calls = writing_mock(monkeypatch)
    _issue(monkeypatch, "`sh -n x.sh` ist grün", NO_ERROR)
    result = _start_with(
        tmp_path, project,
        f"[tool.ki-dev.handoff.preflight]\nchecks = {checks}\n",
    )
    document = json.loads(result.stdout)
    assert document["status"] == "stopped", result.output
    assert result.exit_code == 2
    assert "preflight.checks" in document["reason"]
    assert "ohne [[tests]]-Eintrag" not in document["reason"]
    assert not calls


def test_missing_pyproject_stops_before_first_agent_call(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    _issue(monkeypatch, "`sh -n x.sh` ist grün", NO_ERROR)
    (project / "pyproject.toml").unlink()
    path = _without_profile_tests(tmp_path, project)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "r4")
    document = json.loads(result.stdout)
    assert document["status"] == "stopped", result.output
    assert result.exit_code == 2
    assert "pyproject.toml nicht lesbar" in document["reason"]
    assert not calls


def test_overflowing_timeout_stops_start(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch)
    _issue(monkeypatch, "`sh -n x.sh` ist grün", NO_ERROR)
    result = _start_with(
        tmp_path, project,
        "[[tool.ki-dev.handoff.preflight.checks]]\n"
        'name = "unit"\nargv = ["sh", "-n", "x.sh"]\n'
        f"timeout_s = 1{'0' * 309}\n",
    )
    assert not calls, result.output
    assert result.exit_code == 2
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    assert "timeout_s" in document["reason"]

