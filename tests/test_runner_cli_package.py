"""Paket-CLI: Profil, Dispatch, Budgethalt und lesbare Nachweise."""

import hashlib
import json
import sys
from dataclasses import replace

import pytest
from typer.testing import CliRunner

from ki_dev.adapter.executors import TurnResult, TurnStatus
from ki_dev.adapter.mock import MockAnswers
from ki_dev.cli import main
from ki_dev.flow.model import load_flow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests.executor_specs import BOOKED
from tests.guideline_fixtures import write_guidelines
from tests.handoff_fixtures import _command, _preflight_project
from tests.test_runner_dispatch_budget import USAGE, _event

runner = CliRunner()


@pytest.fixture
def project(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    _preflight_project(
        work, checks=f'[{_command("unit", "print(1)")}]'
    )
    write_guidelines(work)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: BeadInput(
            id="x-1", title="Auftrag", description="Beschreibung",
            design="Design",
            acceptance_criteria="1. [error] Ergebnis",
        ),
    )
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    catalog = ReviewOps.catalog

    def static_catalog(self, call):
        specs = dict(catalog(self, call))
        # Wie in finalize_helpers: Der StaticFinalizer braucht keine
        # echten Review-Referenzen; die Bindung braucht eine Eingabe.
        specs["git.freeze"] = replace(
            specs["git.freeze"],
            input_defaults={"reviewed_refs": dict},
        )
        return specs

    monkeypatch.setattr(ReviewOps, "catalog", static_catalog)
    return work


def profile(tmp_path, project, *, bound=6, review=None, review_count=1):
    if review is None:
        review = [{
            "event": "PASS", "detail": "", "requirement_ref": None,
            "answers": dict.fromkeys(
                load_flow("implement").review_questions, "geprüft"
            ), "observations": [],
        }] * review_count
    path = tmp_path / "profile.toml"
    path.write_text(
        f'workdir = {json.dumps(str(project))}\n'
        'access_profile = "write"\n'
        f'[limits]\nmax_agent_calls = {bound}\n'
        '[worker]\nexecutor = "mock"\nanswers = [\'{}\', \'{}\']\n'
        '[review]\nexecutor = "mock"\nanswers = ['
        + ', '.join("'" + json.dumps(item) + "'" for item in review)
        + ']\n[finalization]\n'
        f'target_workdir = {json.dumps(str(project))}\n'
        'target_ref = "refs/heads/main"\ncommit_message = "Fertig"\n'
        '[usage_task]\nbead_id = "x-1"\ntask_revision = "v1"\n'
        'family_id = "x"\nfamily_revision = "v1"\n'
        '[[tests]]\nname="profile-unit"\n'
        f'argv=[{json.dumps(sys.executable)}, "-c", "print(2)"]\n'
    )
    return path


def invoke(tmp_path, *args):
    return runner.invoke(
        cli.commands(load_flow("implement"), tmp_path / "flow.toml"),
        [*args, "--runs-dir", str(tmp_path / "runs")],
    )


def writing_mock(monkeypatch, *, metered=False):
    original = MockAnswers.ask
    calls = []

    def ask(self, request):
        calls.append(request)
        (request.workdir / "result.txt").write_text(
            f"Ergebnis {len(calls)}\n"
        )
        answer = original(self, request)
        if metered:
            self.last_result = TurnResult(
                TurnStatus.OK, 0, answer, "", (), 0.0,
                usage=USAGE, usage_event=_event(),
            )
        return answer

    monkeypatch.setattr(MockAnswers, "ask", ask)
    if metered:
        factory = cli.executors

        def booked(*args, **kwargs):
            agents = factory(*args, **kwargs)
            for agent in agents.values():
                agent.spec = BOOKED
            return agents

        monkeypatch.setattr(cli, "executors", booked)
    return calls


def test_start_finishes_and_manifest_proves_profile(
    tmp_path, project, monkeypatch
):
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "r7")
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "finished"
    assert document["run_id"] == "r7"
    assert document["state"] == "finished"
    store = RunStore(tmp_path / "runs", "r7")
    manifest = store.load_manifest()
    assert manifest["profile"] == {
        "path": str(path),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    assert "safety_limits" not in manifest
    record = store.load_record()
    assert record["limits"]["run"]["max_agent_calls"] == 6
    assert record["data"]["bead_id"] == "x-1"
    assert record["data"]["run_base"]
    assert record["data"]["usage_task"]["task_revision"] == "v1"


def test_budget_halts_and_status_only_reads(
    tmp_path, project, monkeypatch
):
    calls = writing_mock(monkeypatch, metered=True)
    path = profile(tmp_path, project, bound=1)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "budget")
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    assert document["state"] == "implement.review"
    assert document["reason"]
    assert document["usage"]["calls"] == 1
    assert document["usage"]["tokens"] == 30
    assert len(calls) == 1
    root = tmp_path / "runs" / "budget"
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

    def forbidden(*_args, **_kwargs):
        pytest.fail("Status lädt weder Profil noch Executor")

    monkeypatch.setattr(cli, "executors", forbidden)
    monkeypatch.setattr(cli, "load_profile", forbidden)
    path.unlink()
    result = invoke(tmp_path, "status", "budget")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == document
    assert before == {
        p: p.read_bytes() for p in root.rglob("*") if p.is_file()
    }


@pytest.mark.parametrize(
    ("contents", "field"),
    [(None, "$"), ("[", "$"),
     ('workdir = 1\naccess_profile="write"\n'
      '[finalization]\ntarget_workdir="/tmp"\n'
      'target_ref="main"\ncommit_message="x"', "workdir"),
     ('workdir="/tmp"\naccess_profile="write"', "finalization")],
)
def test_invalid_profile_exits_two_with_field_path(
    tmp_path, contents, field
):
    path = tmp_path / "invalid.toml"
    if contents is not None:
        path.write_text(contents)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert field in result.output
    assert not (tmp_path / "runs").exists()


def test_history_contains_round_checks_review_and_completion(
    tmp_path, project, monkeypatch
):
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "history")
    assert result.exit_code == 0, result.output
    result = invoke(tmp_path, "history", "history")
    assert result.exit_code == 0, result.output
    for expected in ("Runde 1", "Tests", "profile-unit bestanden",
                     "Review", "PASS", "Abschluss"):
        assert expected in result.output


def test_public_flow_loads_package_cli(tmp_path, capsys):
    with pytest.raises(SystemExit) as raised:
        main(["-f", "implement", "--help"])
    assert raised.value.code == 0
    output = capsys.readouterr().out
    assert all(command in output for command in
               ("start", "status", "history"))
    assert "resume" in output


@pytest.mark.parametrize("missing_role", [None, "writer", "checker"])
def test_commands_accept_another_package(
    tmp_path, project, monkeypatch, missing_role
):
    import tomllib

    from ki_dev.flow.model import parse_flow
    from tests.test_package_projection import _FLOW

    flow = parse_flow(tomllib.loads(_FLOW))
    path = profile(tmp_path, project)
    source = path.read_text().replace(
        '[review]\nexecutor = "mock"',
        '[writer]\nexecutor = "mock"',
    )
    source += '\n[checker]\nexecutor="mock"\nanswers=[\'{}\']\n'
    if missing_role:
        start = source.index(f"[{missing_role}]\n")
        end = source.find("\n[", start)
        source = source[:start] + (source[end + 1:] if end >= 0 else "")
    path.write_text(source)
    # The three roles share this package's own answer contract.
    original = cli.executors

    def answers(*args, **kwargs):
        agents = original(*args, **kwargs)
        for agent in agents.values():
            agent.answers = ['{"report":"ready"}']
        return agents

    monkeypatch.setattr(cli, "executors", answers)
    app = cli.commands(replace(flow, root=load_flow("map").root), path)
    result = runner.invoke(app, [
        "start", "x-1", "--profile", str(path), "--run-id", "other",
        "--runs-dir", str(tmp_path / "runs"),
    ])
    if missing_role:
        assert result.exit_code == 2, result.output
        assert f"{missing_role}: required" in result.output
        assert not (tmp_path / "runs").exists()
    else:
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["status"] == "finished"


def test_history_preserves_two_rounds_and_each_verdict(
    tmp_path, project, monkeypatch
):
    writing_mock(monkeypatch)
    answers = dict.fromkeys(
        load_flow("implement").review_questions, "geprüft"
    )
    path = profile(tmp_path, project, review=[
        {"event": "fix", "detail": "Test ergänzen",
         "requirement_ref": "AC1", "answers": answers,
         "observations": []},
        {"event": "PASS", "detail": "", "requirement_ref": None,
         "answers": answers, "observations": ["Später vereinfachen"]},
    ])
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "rounds")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    result = invoke(tmp_path, "history", "rounds")
    assert result.exit_code == 0, result.output
    for expected in ("Runde 1", "Runde 2", "2 Runden",
                     "fix (AC1): Test ergänzen", "PASS",
                     "Beobachtung: Später vereinfachen"):
        assert expected in result.output


@pytest.mark.parametrize("role", ["worker", "review"])
def test_missing_flow_role_rejected_before_effects(
    tmp_path, project, monkeypatch, role
):
    path = profile(tmp_path, project)
    source = path.read_text()
    start = source.index(f"[{role}]\n")
    end = source.index("\n[", start)
    path.write_text(source[:start] + source[end + 1:])

    def forbidden(*_args, **_kwargs):
        pytest.fail("Ungültiges Profil darf keine Wirkung starten")

    monkeypatch.setattr(cli, "read_issue", forbidden)
    monkeypatch.setattr(cli, "_finalizer", forbidden)
    monkeypatch.setattr(cli, "executors", forbidden)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert f"{role}: required" in result.output
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    "missing",
    [None, "bead_id", "task_revision", "family_id", "family_revision"],
)
def test_incomplete_usage_task_rejected_before_effects(
    tmp_path, project, monkeypatch, missing
):
    path = profile(tmp_path, project)
    source = path.read_text()
    if missing is None:
        start = source.index("[usage_task]\n") + len("[usage_task]\n")
        end = source.index("[[tests]]", start)
        source = source[:start] + source[end:]
    else:
        source = "\n".join(
            line for line in source.splitlines()
            if not line.startswith(f"{missing} = ")
        )
    path.write_text(source)

    def forbidden(*_args, **_kwargs):
        pytest.fail("Ungültiges Profil darf keine Wirkung starten")

    monkeypatch.setattr(cli, "read_issue", forbidden)
    monkeypatch.setattr(cli, "executors", forbidden)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    field = missing or "bead_id"
    assert f"usage_task.{field}: required" in result.output
    assert not (tmp_path / "runs").exists()
