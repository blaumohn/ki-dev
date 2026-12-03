"""Läufe über die CLI für die Startprüfung der Eingaben."""

import json
from dataclasses import replace

from typer.testing import CliRunner

from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import Operation, load_flow
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.runner import cli
from tests.test_recheck_start import _flow as recheck_flow

HEADLINE = "Eingaben des Laufs fehlen"


def set_refs(monkeypatch, *refs):
    issue = BeadInput(
        id="x-1", title="Untersuchung", description="Frage",
        design="Lesen", source_refs=list(refs),
        acceptance_criteria="1. Ergebnis mit Fundstelle",
    )
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)


def investigate_profile(tmp_path, work, *, bound=6):
    review = {"event": "PASS", "detail": "", "requirement_ref": None}
    path = tmp_path / "investigate.toml"
    path.write_text(
        f"workdir = {json.dumps(str(work))}\n"
        'access_profile = "read"\n'
        f"[limits]\nmax_agent_calls = {bound}\n"
        '[worker]\nexecutor = "mock"\n'
        "answers = ['{\"feedback\": \"Befund\"}']\n"
        '[review]\nexecutor = "mock"\n'
        f"answers = ['{json.dumps(review)}']\n"
        f"[finalization]\ntarget_workdir = {json.dumps(str(work))}\n"
        'target_ref = "HEAD"\ncommit_message = "Untersuchung"\n'
    )
    return path


def record_calls(monkeypatch):
    seen = []
    original = MockAnswers.ask

    def ask(self, request):
        seen.append(request)
        return original(self, request)

    monkeypatch.setattr(MockAnswers, "ask", ask)
    return seen


def invoke_flow(tmp_path, flow, *args):
    if isinstance(flow, str):
        flow = load_flow(flow)
    return CliRunner().invoke(
        cli.commands(flow, tmp_path / "flow.toml"),
        [*args, "--runs-dir", str(tmp_path / "runs")],
    )


def start_flow(tmp_path, flow, path):
    return invoke_flow(
        tmp_path, flow, "start", "x-1", "--profile", str(path),
        "--run-id", "r",
    )


def assert_halted(tmp_path, monkeypatch, flow, path):
    """Exit 2 ohne Agentenaufruf und ohne Lauf; liefert die Meldung."""
    calls = record_calls(monkeypatch)
    result = start_flow(tmp_path, flow, path)
    assert result.exit_code == 2, (result.output, result.exception)
    assert calls == []
    assert not (tmp_path / "runs").exists()
    return result.stderr


def assert_finished(result):
    assert result.exit_code == 0, (result.output, result.exception)
    status = json.loads(result.stdout)["status"]
    assert status == "finished", result.output


def with_recheck(name):
    """Ablauf wie :func:`recheck_flow`, auf beliebiger Grundlage."""
    flow = load_flow(name)
    final = flow.states["finished"]
    operations = (*final.operations, Operation(do="other_name"))
    return replace(
        flow,
        bindings={
            **flow.bindings,
            "other_name": recheck_flow().bindings["other_name"],
        },
        states={
            **flow.states,
            "finished": replace(final, operations=operations),
        },
    )


def add_recheck(path, argv, stdin_file=None):
    table = f"\n[recheck]\nargv = {json.dumps(argv)}\n"
    if stdin_file is not None:
        table += f"stdin_file = {json.dumps(stdin_file)}\n"
    path.write_text(path.read_text() + table)
    return path


def add_container(tmp_path, path):
    launcher = tmp_path / "agent-container"
    launcher.touch()
    path.write_text(
        path.read_text()
        + f"\n[container]\nlauncher = {json.dumps(str(launcher))}\n"
    )
    return path


def use_test_program(path, program):
    """``argv`` des Prüfbefehls aus ``[[tests]]`` ersetzen."""
    head = path.read_text().split("[[tests]]")[0]
    path.write_text(
        f'{head}[[tests]]\nname="profile-unit"\n'
        f"argv={json.dumps([program])}\n"
    )
    return path
