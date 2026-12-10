"""status --wait: blockierend auf Halt oder Ende eines Laufs warten."""

import json
import time
from functools import partial

import pytest

from ki_dev.run_store import RunStore
from ki_dev.runner import cli, status_wait
from tests.test_runner_blocked_review_turn import _agents
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project
from tests.test_runner_cli_reconcile import aborted
from tests.test_runner_cli_resume import start, store
from tests.test_runner_status_hint import _files


class FakeClock:
    """Ersatzuhr; ``sleep`` rückt sie vor und ruft ``on_sleep``."""

    def __init__(self, on_sleep=lambda: None):
        self.now = 100.0
        self.sleeps = []
        self.on_sleep = on_sleep

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        self.on_sleep()


def fake_time(monkeypatch, on_sleep=lambda: None):
    """CLI-Aufruf mit Ersatzuhr warten lassen; Sperre bleibt echt."""
    fake = FakeClock(on_sleep)
    monkeypatch.setattr(cli, "wait_until_released", partial(
        status_wait.wait_until_released,
        clock=fake.time, sleep=fake.sleep,
    ))
    return fake


def no_sleep():
    raise AssertionError("--wait darf hier nicht schlafen")


def status(tmp_path, *args):
    result = invoke(tmp_path, "status", "r7", *args)
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def finished(tmp_path, project, monkeypatch):
    writing_mock(monkeypatch)
    assert start(tmp_path, profile(tmp_path, project))["status"] == (
        "finished"
    )


def halted(tmp_path, project, monkeypatch):
    _agents(monkeypatch, [
        {"event": "blocked", "feedback": "Voraussetzung fehlt"},
    ], [])
    initial = start(tmp_path, profile(tmp_path, project))
    assert initial["status"] == "awaiting_input"


def test_wait_returns_when_run_finishes(
    tmp_path, project, monkeypatch,
):
    finished(tmp_path, project, monkeypatch)
    run = store(tmp_path)
    record = run.load_record()
    running = {**record, "status": "running"}
    run.record_path.write_text(json.dumps(running))
    monkeypatch.setattr(status_wait, "POLL_S", 0.01)
    handle = run.acquire_writer()
    sleeps = []

    def finish_during_wait(seconds):
        # Erst der erste Schlaf beendet den Lauf: Die Freigabe fällt
        # so sicher in die Wartezeit.
        if not sleeps:
            run.record_path.write_text(json.dumps(record))
            handle.close()
        sleeps.append(seconds)
        time.sleep(seconds)

    monkeypatch.setattr(cli, "wait_until_released", partial(
        status_wait.wait_until_released, sleep=finish_during_wait,
    ))
    try:
        began = time.monotonic()
        document = status(tmp_path, "--wait", "30")
        assert time.monotonic() - began < 30
    finally:
        handle.close()
    assert sleeps == [0.01]
    assert document["status"] == "finished"


def test_wait_includes_halt_note_written_under_lock(
    tmp_path, project, monkeypatch,
):
    halted(tmp_path, project, monkeypatch)
    run = store(tmp_path)
    revision = run.load_record()["revision"]
    note = run.run_dir / "handoffs" / (
        f"rev{revision:06d}-awaiting_input.json"
    )
    pending = note.with_suffix(".pending")
    note.rename(pending)
    handle = run.acquire_writer()

    def write_note():
        pending.rename(note)
        handle.close()

    fake = fake_time(monkeypatch, write_note)
    try:
        document = status(tmp_path, "--wait", "60")
    finally:
        handle.close()
    assert fake.sleeps == [status_wait.POLL_S]
    assert document["status"] == "awaiting_input"
    assert document["next"] == (
        "ki-dev -f implement resume r7 --answer ANTWORT_JSON"
    )
    assert document["answers"] == ["accept", "correct"]


def test_wait_expires_while_writer_stays_active(
    tmp_path, project, monkeypatch,
):
    aborted(tmp_path, project, monkeypatch)
    fake = fake_time(monkeypatch)
    with store(tmp_path).acquire_writer():
        document = status(tmp_path, "--wait", "12")
    assert sum(fake.sleeps) == 12
    assert document["status"] == "running"
    assert "next" not in document


def test_wait_returns_aborted_when_process_ends(
    tmp_path, project, monkeypatch,
):
    aborted(tmp_path, project, monkeypatch)
    handle = store(tmp_path).acquire_writer()
    fake = fake_time(monkeypatch, handle.close)
    try:
        document = status(tmp_path, "--wait", "60")
    finally:
        handle.close()
    assert len(fake.sleeps) == 1
    assert document["status"] == "aborted"
    assert document["next"] == "ki-dev -f implement resume r7"


@pytest.mark.parametrize("prepare", [halted, finished])
def test_wait_on_settled_run_matches_plain_status(
    tmp_path, project, monkeypatch, prepare,
):
    prepare(tmp_path, project, monkeypatch)
    fake_time(monkeypatch, no_sleep)
    plain = invoke(tmp_path, "status", "r7")
    waited = invoke(tmp_path, "status", "r7", "--wait", "60")
    assert plain.exit_code == waited.exit_code == 0, waited.output
    assert waited.stdout == plain.stdout


@pytest.mark.parametrize("seconds,expected", [
    (12, [5.0, 5.0, 2.0]), (3, [3.0]), (10, [5.0, 5.0]),
])
def test_wait_polls_every_five_seconds_up_to_deadline(
    tmp_path, seconds, expected,
):
    run = RunStore(tmp_path, "r7")
    fake = FakeClock()
    with run.acquire_writer():
        status_wait.wait_until_released(
            run, seconds, clock=fake.time, sleep=fake.sleep,
        )
    assert fake.sleeps == expected


def test_wait_changes_no_file(tmp_path, project, monkeypatch):
    aborted(tmp_path, project, monkeypatch)
    fake = fake_time(monkeypatch)
    with store(tmp_path).acquire_writer():
        before = _files(tmp_path / "runs")
        status(tmp_path, "--wait", "7")
        assert _files(tmp_path / "runs") == before
    status(tmp_path, "--wait", "7")
    assert _files(tmp_path / "runs") == before
    assert fake.sleeps


@pytest.mark.parametrize("option", ["--wait=0", "--wait=-1"])
def test_wait_rejects_non_positive_seconds(
    tmp_path, monkeypatch, option,
):
    fake_time(monkeypatch, no_sleep)
    result = invoke(tmp_path, "status", "unknown", option)
    assert result.exit_code == 2, result.output
    assert "--wait: mindestens 1 Sekunde" in result.stderr
    assert "Datensatz fehlt" not in result.stderr


def test_wait_for_unknown_run_fails_at_once(tmp_path, monkeypatch):
    fake_time(monkeypatch, no_sleep)
    result = invoke(tmp_path, "status", "unknown", "--wait", "60")
    assert result.exit_code == 2, result.output
    assert "Datensatz fehlt" in result.stderr


def test_status_help_describes_wait(tmp_path, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    result = invoke(tmp_path, "status", "--help")
    assert result.exit_code == 0, result.output
    assert "--wait" in result.output
    assert "SEKUNDEN" in result.output
    text = " ".join(result.output.replace("│", " ").split())
    assert "quota_waiting" in text
    assert "status bleibt dann running" not in text
