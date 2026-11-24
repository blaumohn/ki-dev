"""map, graph und materialize laufen über start und resume."""

import json
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from ki_dev.adapter.executors.container import ContainerProcess
from ki_dev.flow.model import load_flow
from ki_dev.flow_ops import load_ops
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.runner import cli
from ki_dev.runner.beads import BeadsMount
from tests.handoff_fixtures import _preflight_project
from tests.test_agent_container import _worktree
from tests.test_investigate_flow import PASS, write_guidelines

FLOWS = ["map", "graph", "materialize"]


def _issue(source_refs):
    return BeadInput(
        id="x-1",
        title="Planung",
        description="Notizen",
        design="Kartieren",
        acceptance_criteria="1. Karte mit Fundstelle",
        source_refs=source_refs,
    )


@pytest.fixture
def project(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    _preflight_project(work, checks="[]")
    write_guidelines(work)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    return work


def _profile(tmp_path, project) -> Path:
    path = tmp_path / "profile.toml"
    path.write_text(
        f"workdir = {json.dumps(str(project))}\n"
        'access_profile = "write"\n'
        '[worker]\nexecutor = "mock"\nanswers = ["{}"]\n'
        '[review]\nexecutor = "mock"\nanswers = '
        + json.dumps([json.dumps(PASS)])
        + "\n[finalization]\n"
        f"target_workdir = {json.dumps(str(project))}\n"
        'target_ref = "HEAD"\ncommit_message = "Planung"\n',
        encoding="utf-8",
    )
    return path


def _start(tmp_path, project, name):
    return CliRunner().invoke(
        cli.commands(load_flow(name), tmp_path / "flow.toml"),
        [
            "start", "x-1",
            "--profile", str(_profile(tmp_path, project)),
            "--run-id", "planung",
            "--runs-dir", str(tmp_path / "runs"),
        ],
    )


@pytest.mark.parametrize("name", FLOWS)
def test_mock_run_finishes(tmp_path, project, monkeypatch, name):
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: _issue(["notizen.md:1"])
    )
    result = _start(tmp_path, project, name)
    if result.exception:
        raise result.exception
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    flow = load_flow(name)
    assert flow.ops == "ki_dev.runner.cli"


@pytest.mark.parametrize("name", FLOWS)
def test_write_role_binds_original_beads(tmp_path, name):
    main, worktree = _worktree(tmp_path)
    mounts = BeadsMount(worktree, tmp_path / "run")
    with mounts.scope():
        process = mounts.process(
            ContainerProcess(Path("launcher")), load_flow(name), name
        )
        assert process.beads_source == main / ".beads"


@pytest.mark.parametrize("name", FLOWS)
def test_cli_offers_start_and_resume(name):
    flow = load_flow(name)
    command = typer.main.get_command(load_ops(flow, Path("flow.toml")))
    assert {"start", "resume"} <= set(command.commands)


def test_map_without_source_refs_stops_before_agent_call(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(cli, "read_issue", lambda *_: _issue(None))
    result = _start(tmp_path, project, "map")
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    assert "metadata.handoff.source_refs" in document["reason"]
    assert document["usage"]["calls"] == 0
