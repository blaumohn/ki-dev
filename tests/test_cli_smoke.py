"""Öffentlicher Paketeinstieg und Bindung an das Runner-Profil."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ki_dev.cli import app, main
from ki_dev.flow import model
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runner.limits import EMPTY_FLOW_SCHEMA

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)

runner = CliRunner()


@pytest.fixture(autouse=True)
def isolated_flow(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KI_DEV_FLOW_PATH", raising=False)


def _main(capsys, *args):
    with pytest.raises(SystemExit) as raised:
        main(list(args))
    out, err = capsys.readouterr()
    return raised.value.code, out, err


def test_root_help_names_flow_option_and_no_run_command():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "ki-dev -f NAME" in result.output
    assert "│ run " not in result.output
    assert "loop" not in result.output


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("planning",), "No such command 'planning'"),
        (
            ("-f", "implement", "planning", "extra"),
            "unexpected extra argument",
        ),
    ],
    ids=["global", "implement"],
)
def test_unknown_command_fails_without_traceback(capsys, args, message):
    code, out, err = _main(capsys, *args)
    assert code != 0
    assert message in err
    assert "Traceback" not in out + err


def test_flow_help_lists_package_commands(capsys):
    code, out, err = _main(capsys, "-f", "implement", "--help")
    assert code == 0
    for command in ("start", "resume", "status", "history"):
        assert command in out
    assert "implement.toml" in err


def test_flow_option_needs_a_name(capsys):
    code, _, err = _main(capsys, "-f")
    assert code == 2
    assert "Namen" in err


def test_unknown_flow_names_every_place_searched(
    capsys, monkeypatch,
):
    monkeypatch.setenv("KI_DEV_FLOW_PATH", "/nirgends")
    code, _, err = _main(capsys, "-f", "nix")
    assert code == 2
    assert "nix.toml" in err and "/nirgends" in err


def _flow_without_commands(tmp_path):
    shipped = Path(model.__file__).parent
    text = (shipped / "map.toml").read_text()
    path = tmp_path / "ohne_commands.toml"
    path.write_text(text.replace(
        'name = "map"', 'name = "ohne_commands"', 1,
    ).replace(
        'ops = "ki_dev.runner.cli"',
        'ops = "ki_dev.flow_ops.review"', 1,
    ))
    shutil.copytree(shipped / "templates", tmp_path / "templates")
    return path


def test_flow_with_package_ops_only_has_no_commands(capsys, tmp_path):
    _flow_without_commands(tmp_path)
    code, _, err = _main(capsys, "-f", "ohne_commands", "x")
    assert code == 2
    assert "ki_dev.flow_ops.review ohne commands" in err


def _local_flow(tmp_path):
    shipped = Path(model.__file__).parent
    text = (shipped / "implement.toml").read_text()
    path = tmp_path / "implement.toml"
    path.write_text(text)
    shutil.copytree(shipped / "templates", tmp_path / "templates")
    return path


def test_flow_file_in_cwd_wins(capsys, tmp_path):
    path = _local_flow(tmp_path)
    path.write_text(path.read_text().replace(
        'name = "implement"', 'name = "local_implementation"', 1,
    ))
    code, out, err = _main(capsys, "-f", "implement", "--help")
    assert code == 0
    assert "local_implementation" in out
    assert str(path) in err


def test_flow_template_error_names_flow_file(capsys, tmp_path):
    path = _local_flow(tmp_path)
    shutil.rmtree(tmp_path / "templates")
    code, _, err = _main(capsys, "-f", "implement", "--help")
    assert code == 2
    assert str(path) in err
    assert "Vorlage" in err


PROFILE = """\
workdir = "."
access_profile = "write"
[finalization]
target_workdir = "."
target_ref = "refs/heads/main"
commit_message = "Abschluss"
[worker]
executor = "claude"
model = "m"
effort = "low"
[review]
executor = "codex"
model = "m"
effort = "low"
"""


class FakeRendering:
    def use_flow_limits(self, flow_limits):
        self.flow_limits = flow_limits


def _fake_runner(monkeypatch, seen):
    class FakeRunner:
        roles = ("review", "worker")
        flow_limits: dict = {}
        flow_limits_schema = EMPTY_FLOW_SCHEMA
        phases = 1

        def start(self, data, *, limits, manifest_extra):
            seen.update(data=data, limits=limits,
                        manifest=manifest_extra)

    def build(
        flow, profile, store, issue, *, ops, image, rejected=None,
    ):
        seen.update(profile=profile, store=store, issue=issue)
        return FakeRunner(), FakeRendering()

    monkeypatch.setattr(cli, "_runner", build)
    monkeypatch.setattr(cli, "read_issue", lambda bead, _: BeadInput(
        id=bead, title="Auftrag", description="Beschreibung",
        design="Design", acceptance_criteria="1. [error] Ergebnis",
    ))
    monkeypatch.setattr(cli, "capture_git_ref",
                        lambda _: type("Ref", (), {"value": "base"})())
    monkeypatch.setattr(cli, "beads_store_exists", lambda _: False)
    monkeypatch.setattr(cli, "status_document",
                        lambda _: {"status": "finished"})


def test_bead_starts_run_with_profile_and_adapter_override(
    capsys, monkeypatch, tmp_path, state_home,
):
    path = tmp_path / ".ki-dev/profiles/default.toml"
    path.parent.mkdir(parents=True)
    path.write_text(PROFILE)
    seen = {}
    _fake_runner(monkeypatch, seen)
    code, out, _ = _main(
        capsys, "-f", "implement", "p-1", "--adapter", "review=manual",
    )
    assert code == 0
    assert json.loads(out)["status"] == "finished"
    assert seen["profile"].roles["worker"]["executor"] == "claude"
    assert seen["profile"].roles["review"]["executor"] == "manual"
    assert seen["data"]["bead_id"] == "p-1"
    assert seen["issue"].id == "p-1"
    assert seen["store"].root.parent == state_home / "ki-dev/runs"
    reference = seen["manifest"]["profile"]
    assert reference["path"] == str(path)
    assert len(reference["sha256"]) == 64


@pytest.mark.parametrize(
    ("value", "message"),
    [("claude", "erlaubte Werte: inbox, manual, mock"),
     ("review=claude", "erlaubte Werte: inbox, manual, mock"),
     ("planner=manual", "Rolle")],
)
def test_adapter_argument_rejects_session_adapters_and_roles(
    capsys, tmp_path, value, message,
):
    (tmp_path / "p.toml").write_text(PROFILE)
    code, _, err = _main(
        capsys, "-f", "implement", "p-1", "--profile", "p.toml",
        "--adapter", value,
    )
    assert code == 2
    assert message in err


def test_profile_must_not_carry_the_task(capsys, tmp_path):
    (tmp_path / "p.toml").write_text('task = "x"\n' + PROFILE)
    code, _, err = _main(
        capsys, "-f", "implement", "p-1", "--profile", "p.toml",
    )
    assert code == 2
    assert "task" in err


def test_resume_passes_bound_answer(capsys, monkeypatch, tmp_path):
    seen = {}

    def resume(flow, store, profile, answer, accept_beads, reconcile,
               **options):
        seen.update(run_id=store.run_id, answer=answer,
                    accept_beads=accept_beads,
                    adapter=options["adapter"])
        return {"status": "awaiting_input"}

    monkeypatch.setattr(cli, "resume_run", resume)
    RunStore(tmp_path, "run-1").initialize({})
    answer = CORRECT
    code, _, _ = _main(
        capsys, "-f", "implement", "resume", "run-1",
        "--answer", answer, "--accept-beads", "b2",
        "--runs-dir", str(tmp_path), "--adapter", "review=manual",
    )
    assert code == 0
    assert seen == {
        "run_id": "run-1", "answer": answer, "accept_beads": "b2",
        "adapter": ["review=manual"],
    }
