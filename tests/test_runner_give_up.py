"""Angehaltenen Lauf aufgeben (``give-up``): Ende ohne Ergebnis, kein
gehaltenes Agent-Image, Abweisungen ohne Änderung am Datensatz."""

import json
import shutil

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import load_flow
from ki_dev.flow_ops.review.model import FinalizationModel
from ki_dev.handoff.turn import bind_package
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner import cli
from ki_dev.runner.give_up import give_up
from ki_dev.runner.held_images import HeldImage, held_images
from ki_dev.runner.protocol import RUN_DOC
from tests.test_runner_cli_package import invoke, profile, runner
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_dispatch import FLOW, Inbox, _runner

HALT = RUN_DOC["states"]["lauf"]["states"]["halt"]["states"]
OPEN = [name for name, item in HALT.items() if not item.get("final")]


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def store(tmp_path):
    return RunStore(tmp_path / "runs", "r7")


@pytest.fixture
def stopped(tmp_path, project, store):
    """Lauf r7 des echten Ausführers, an der Aufrufgrenze angehalten."""
    document = start(tmp_path, project, bound=1)
    assert document["status"] == "stopped"
    return store


def start(tmp_path, project, *, bound=6):
    path = profile(tmp_path, project, bound=bound)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "r7")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def lock(store):
    return store.root / f".{store.run_id}.lock"


def test_give_up_finishes_halted_run_with_reason(tmp_path, stopped):
    result = invoke(tmp_path, "give-up", "r7")

    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert (document["status"], document["reason"]) == (
        "finished", "aufgegeben"
    )
    assert stopped.load_record()["status"] == "finished"
    shown = invoke(tmp_path, "status", "r7")
    assert json.loads(shown.stdout) == document
    last = stopped.load_events()[-1]
    assert (last["region"], last["event"], last["target"]) == (
        "halt", "give_up", "finished"
    )


@pytest.mark.parametrize("status", OPEN)
def test_every_open_status_can_be_given_up(stopped, status):
    record = stopped.load_record()
    record["status"] = status
    record["machine"]["state"] = [
        status if name == "stopped" else name
        for name in record["machine"]["state"]
    ]
    stopped.save_record(record)
    flow = load_flow("implement")

    document = give_up(flow, bind_package(flow).model, stopped)

    assert (document["status"], document["reason"]) == (
        "finished", "aufgegeben"
    )


def test_aborted_run_can_be_given_up(
    tmp_path, project, store, monkeypatch,
):
    def interrupt(_self, _request):
        raise KeyboardInterrupt

    monkeypatch.setattr(MockAnswers, "ask", interrupt)
    path = profile(tmp_path, project)
    invoke(tmp_path, "start", "x-1", "--profile", str(path),
           "--run-id", "r7")
    shown = invoke(tmp_path, "status", "r7")
    assert json.loads(shown.stdout)["status"] == "aborted"
    assert store.load_record()["status"] == "running"

    result = invoke(tmp_path, "give-up", "r7")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["reason"] == "aufgegeben"
    assert store.load_record()["status"] == "finished"


def test_given_up_run_holds_no_image(tmp_path):
    run = _runner(tmp_path / "repo", {"worker": Inbox()})
    run.start({"task": {"agent_image": "ki-dev-agent:v-1"}})
    assert held_images(tmp_path) == [
        HeldImage("ki-dev-agent:v-1", "repo", "b")
    ]

    give_up(FLOW, FinalizationModel, run.store)

    assert held_images(tmp_path) == []


def test_resume_of_given_up_run_reports_reason(tmp_path, stopped):
    invoke(tmp_path, "give-up", "r7")
    record = stopped.record_path.read_bytes()

    result = invoke(tmp_path, "resume", "r7")

    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert (document["status"], document["reason"]) == (
        "finished", "aufgegeben"
    )
    assert stopped.record_path.read_bytes() == record


@pytest.mark.parametrize("integration", [None, {"detail": "abgelehnt"}])
def test_history_names_giving_up_as_end(tmp_path, stopped, integration):
    record = stopped.load_record()
    if integration is not None:
        record["data"]["integration"] = integration
        stopped.save_record(record)
    invoke(tmp_path, "give-up", "r7")

    result = invoke(tmp_path, "history", "r7")

    assert result.exit_code == 0, result.output
    [end] = [
        line for line in result.stdout.splitlines()
        if line.split()[:1] == ["Abschluss"]
    ]
    assert end.split() == ["Abschluss", "aufgegeben"]


def test_history_of_completed_run_keeps_its_end(tmp_path, project):
    assert start(tmp_path, project)["status"] == "finished"
    result = invoke(tmp_path, "history", "r7")
    assert "Abschluss" in result.stdout
    assert "aufgegeben" not in result.stdout


def test_needs_neither_profile_nor_worktree(
    tmp_path, project, stopped, monkeypatch,
):
    def forbidden(*_args, **_kwargs):
        pytest.fail("give-up braucht nur Ablauf und Laufdaten")

    for name in ("read_issue", "executors", "load_profile", "_runner"):
        monkeypatch.setattr(cli, name, forbidden)
    empty = tmp_path / "leer"
    empty.mkdir()
    monkeypatch.chdir(empty)
    shutil.rmtree(project)
    (tmp_path / "profile.toml").unlink()

    result = invoke(tmp_path, "give-up", "r7")

    assert result.exit_code == 0, result.output
    assert stopped.load_record()["status"] == "finished"
    assert list(empty.iterdir()) == []


def test_running_run_is_refused(tmp_path, stopped):
    record = stopped.record_path.read_bytes()

    with stopped.acquire_writer():
        result = invoke(tmp_path, "give-up", "r7")

    assert result.exit_code == 2
    assert "r7" in result.stderr
    assert stopped.record_path.read_bytes() == record


def test_unknown_run_is_refused_without_lock_file(tmp_path, store):
    result = invoke(tmp_path, "give-up", "r7")

    assert result.exit_code == 2
    assert "Lauf r7: Datensatz fehlt" in result.stderr
    assert not lock(store).exists()


def test_finished_run_is_refused(tmp_path, project, store):
    assert start(tmp_path, project)["status"] == "finished"
    record = store.record_path.read_bytes()

    result = invoke(tmp_path, "give-up", "r7")

    assert result.exit_code == 2
    assert "Lauf r7 ist bereits beendet" in result.stderr
    assert store.record_path.read_bytes() == record


def test_run_finished_after_first_read_is_refused(stopped, monkeypatch):
    """Ein anderer Aufruf beendet den Lauf vor der Schreibsperre."""
    flow = load_flow("implement")
    model = bind_package(flow).model
    before = stopped.load_record()
    give_up(flow, model, stopped)
    record = stopped.record_path.read_bytes()
    reads = iter([before])
    load = RunStore.load_record
    monkeypatch.setattr(
        RunStore, "load_record",
        lambda self: next(reads, None) or load(self),
    )

    with pytest.raises(RunStoreError, match="r7 ist bereits beendet"):
        give_up(flow, model, stopped)

    assert stopped.record_path.read_bytes() == record


def test_run_of_changed_flow_is_refused(tmp_path, stopped):
    record = stopped.load_record()
    record["digest"] = "anderer Ablauf"
    stopped.save_record(record)
    before = stopped.record_path.read_bytes()

    result = invoke(tmp_path, "give-up", "r7")

    assert result.exit_code == 2
    assert "Paket wurde seit Laufbeginn verändert" in result.stderr
    assert stopped.record_path.read_bytes() == before


def test_run_of_another_flow_is_refused(tmp_path, stopped):
    before = stopped.record_path.read_bytes()

    result = runner.invoke(
        cli.commands(load_flow("map"), tmp_path / "flow.toml"),
        ["give-up", "r7", "--runs-dir", str(stopped.root)],
    )

    assert result.exit_code == 2
    assert "Paket wurde seit Laufbeginn verändert" in result.stderr
    assert stopped.record_path.read_bytes() == before
