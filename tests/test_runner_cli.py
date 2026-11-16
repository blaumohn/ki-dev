"""Lesender Paketstatus und Antworten aus dem Posteingang."""

import json
from pathlib import Path

import pytest

from ki_dev.adapter.contract import RunTask
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.history import status_document
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_dispatch import Inbox
from tests.test_runner_dispatch_budget import Booked, _booked_runner


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _task(run_id: str) -> RunTask:
    return RunTask(
        run_id,
        "Auftrag",
        ("bd:jbr.2",),
        Path("/work"),
        "write",
        acceptance_criteria=("Kriterium 1",),
    )


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*") if path.is_file()
    }


def _waiting_run(tmp_path):
    worker = Booked(["done"])
    review = Inbox()
    runtime = _booked_runner(
        tmp_path, {"worker": worker, "review": review}
    )
    result = runtime.start({}, "implement")
    assert result["status"] == "awaiting_input"
    return runtime, worker, review


def _corrupt_record(tmp_path, mutate):
    store = RunStore(tmp_path, "b")
    document = store.load_record()
    mutate(document)
    store.save_record(document)


def test_status_works_with_relative_runs_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runs = Path(".ki-dev/runs")
    _waiting_run(runs)

    result = status_document(RunStore(runs, "b"))

    assert result["status"] == "awaiting_input"
    assert result["state"] == "implement.review"


def test_status_reports_missing_run_clearly(tmp_path):
    before = _tree(tmp_path)
    with pytest.raises(RunStoreError, match="Datensatz fehlt"):
        status_document(RunStore(tmp_path, "does-not-exist"))
    assert _tree(tmp_path) == before


def test_status_reads_live_run_while_writer_is_open(tmp_path):
    runtime, worker, review = _waiting_run(tmp_path)
    before = _tree(tmp_path)

    first = status_document(runtime.store)
    second = status_document(runtime.store)

    assert first == second
    assert first["status"] == "awaiting_input"
    assert first["state"] == "implement.review"
    assert len(worker.prompts) == len(review.prompts) == 1
    assert _tree(tmp_path) == before


def test_status_ignores_an_unfinished_replacement(tmp_path):
    runtime, _, _ = _waiting_run(tmp_path)
    expected = status_document(runtime.store)
    (runtime.store.run_dir / ".record.json.abc.tmp").write_text("{halb")
    before = _tree(tmp_path)

    assert status_document(runtime.store) == expected
    assert _tree(tmp_path) == before


@pytest.mark.parametrize(
    "mutate,field",
    [
        (lambda d: d.pop("revision"), "record"),
        (lambda d: d.pop("machine"), "record"),
        (lambda d: d.__setitem__("machine", []), "record.machine"),
        (lambda d: d.__setitem__("revision", -7), "record.revision"),
        (lambda d: d.__setitem__("revision", True), "record.revision"),
        (lambda d: d.__setitem__("pending", {"id": "x"}),
         "record.pending"),
    ],
    ids=["revision-fehlt", "maschine-fehlt", "maschine-typ",
         "revision-negativ", "revision-bool", "pending-unvollständig"],
)
def test_status_rejects_an_invalid_record(tmp_path, mutate, field):
    runtime, _, _ = _waiting_run(tmp_path)
    _corrupt_record(tmp_path, mutate)
    before = _tree(tmp_path)

    with pytest.raises(ValueError, match=field):
        status_document(runtime.store)

    assert _tree(tmp_path) == before


def test_status_cli_exits_with_code_2_for_incomplete_record(tmp_path):
    runs = tmp_path / "runs"
    _waiting_run(runs)
    _corrupt_record(runs, lambda d: d.pop("revision"))
    before = _tree(runs)

    result = invoke(tmp_path, "status", "b")

    assert result.exit_code == 2, result.output
    assert "record" in result.stderr
    assert result.stdout == ""
    assert _tree(runs) == before


def test_status_reports_missing_record_clearly(tmp_path):
    store = RunStore(tmp_path, "run-no-record")
    store.initialize({})
    before = _tree(tmp_path)

    with pytest.raises(RunStoreError, match="Datensatz fehlt"):
        status_document(store)

    assert _tree(tmp_path) == before
    assert not store.record_path.exists()


def test_status_leaves_unusable_record_untouched(tmp_path):
    store = RunStore(tmp_path, "run-empty-record")
    store.initialize({})
    store.record_path.touch()
    before = _tree(tmp_path)

    with pytest.raises(RunStoreError):
        status_document(store)

    assert _tree(tmp_path) == before


def test_configured_manual_relay_round_trip(
    monkeypatch, tmp_path, project,
):
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        'executor = "mock"', 'executor = "inbox"', 1,
    ).replace("answers = ['{}', '{}']\n", ""))
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path),
                    "--run-id", "r-1")
    assert result.exit_code == 0, result.output
    halted = json.loads(result.stdout)
    assert halted["status"] == "awaiting_input"
    assert halted["state"] == "implement"
    store = RunStore(tmp_path / "runs", "r-1")
    assert status_document(store) == halted
    (ask,) = (store.run_dir / "inbox").glob("*.input.md")
    ask.with_name(ask.name.replace(".input.", ".answer.")).write_text(
        "{}"
    )
    (project / "result.txt").write_text("Gebaut.\n")

    result = invoke(tmp_path, "resume", "r-1")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    assert status_document(store)["status"] == "finished"
