"""Freigaben für Eskalationshalte über die Paket-CLI."""

import json
import shlex
from types import SimpleNamespace

import pytest

from ki_dev.adapter.contract import AgentTurnError
from ki_dev.adapter.executors import TurnResult, TurnStatus
from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import ChangeMedium, VcsRef
from ki_dev.runner import beads_base
from ki_dev.runner.package import PackageRunner
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project
from tests.test_runner_cli_resume import continued, start, store
from tests.test_runner_halt_hint import verdict

NEXT = "ki-dev -f implement resume r7 --answer ANTWORT_JSON"
COMMAND = (
    "ki-dev -f implement resume r7 --answer "
    """'{"event": "answer"}'"""
)


@pytest.fixture
def refused(tmp_path, project, monkeypatch):
    writing_mock(monkeypatch)
    path = profile(
        tmp_path, project, bound=12,
        review=[verdict(), verdict(), verdict(), verdict("PASS")],
    )
    path.write_text(path.read_text().replace(
        "answers = ['{}', '{}']", "answers = ['{}', '{}', '{}', '{}']",
    ))
    document = start(tmp_path, path)
    assert document["status"] == "paused_interactive"
    assert document["state"] == "implement.review"
    assert document["reason"] == "escalation.changes_refused"
    run = store(tmp_path)
    assert run.load_record()["pending"] is None
    return run, path


def _status(tmp_path):
    result = invoke(tmp_path, "status", "r7")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def _files(run):
    return {
        path: path.read_bytes()
        for path in run.run_dir.rglob("*") if path.is_file()
    }


def test_status_command_releases_then_cli_takes_decision(
    tmp_path, refused,
):
    run, _ = refused
    document = _status(tmp_path)
    assert document["next"] == NEXT
    assert document["answers"] == ["answer"]
    assert document["commands"] == [COMMAND]

    *prefix, command, run_id, option, answer = shlex.split(
        document["commands"][0]
    )
    assert prefix == ["ki-dev", "-f", "implement"]
    result = invoke(tmp_path, command, run_id, option, answer)
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["state"] == "implement.decision"
    assert document["status"] == "awaiting_input"
    assert "correct" in document["answers"]
    resumptions = run.load_record()["data"]["resumptions"]
    assert [row["answer"] for row in resumptions] == [answer]
    assert [
        row["answer"] for row in run.load_messages() if "answer" in row
    ] == [answer]

    _, document = continued(
        tmp_path, "--answer",
        '{"event":"correct","decision_text":"Variante B"}',
    )
    assert document["status"] == "finished"
    history = invoke(tmp_path, "history", "r7")
    assert history.exit_code == 0, history.output
    assert [
        line.split("Mensch", 1)[1].strip()
        for line in history.stdout.splitlines() if "Mensch" in line
    ] == ["answer", "correct"]


def test_legacy_note_keeps_placeholder_and_resume_validates(
    tmp_path, refused,
):
    run, _ = refused
    note, = (run.run_dir / "handoffs").glob("*-paused_interactive.json")
    document = json.loads(note.read_text())
    del document["output_schema"]
    note.write_text(json.dumps(document))

    status = _status(tmp_path)
    assert status["next"] == NEXT
    assert "commands" not in status
    assert "answers" not in status
    _assert_rejected(tmp_path, run, '{"event":"?"}', "event")
    _, status = continued(tmp_path, "--answer", '{"event":"answer"}')
    assert status["state"] == "implement.decision"
    assert status["status"] == "awaiting_input"


def _assert_rejected(tmp_path, run, answer, field, *options):
    before = _files(run)
    args = [] if answer is None else ["--answer", answer]
    result = invoke(tmp_path, "resume", "r7", *args, *options)
    assert result.exit_code == 2, result.output
    assert f"Antwort in implement.review.{field}:" in result.stderr
    assert COMMAND in result.stderr
    assert _files(run) == before


@pytest.mark.parametrize(("answer", "field"), [
    (None, "$"),
    ("", "$"),
    ("  ", "$"),
    ("[", "$"),
    ("[]", "$"),
    ("{}", "event"),
    ('{"event":"?"}', "event"),
    ('{"event":"PASS"}', "event"),
    ('{"event":"correct"}', "event"),
    ('{"event":"answer","extra":true}', "extra"),
])
def test_rejected_release_leaves_run_files_unchanged(
    tmp_path, refused, answer, field,
):
    run, _ = refused
    _assert_rejected(tmp_path, run, answer, field)


def test_rejection_precedes_beads_acceptance_and_profile_refresh(
    tmp_path, refused, monkeypatch,
):
    run, path = refused
    _beads_drift(run, monkeypatch)
    path.write_text(path.read_text().replace(
        '[worker]\n', '[worker]\ntimeout_s=1200\n',
    ))
    _assert_rejected(
        tmp_path, run, '{"event":"correct"}', "event",
        "--accept-beads", "new", "--profile", str(path),
        "--preflight-args", "profile-unit=-v",
    )


def test_accept_beads_does_not_replace_release_answer(
    tmp_path, refused, monkeypatch,
):
    run, _ = refused
    _beads_drift(run, monkeypatch)
    _assert_rejected(tmp_path, run, None, "$", "--accept-beads", "new")
    result = invoke(tmp_path, "resume", "r7", "--accept-beads", "new")
    assert "implement.review.$: Antwort fehlt" in result.stderr
    assert not list(run.run_dir.rglob("*beads-accepted-new*"))


def _beads_drift(run, monkeypatch):
    """Laufbasis ``old``, aktueller Stand ``new`` mit geändertem x-1."""
    record = run.load_record()
    record["data"]["run_base"] = {
        "beads": {"medium": "beads", "value": "old"},
    }
    run.save_record(record)
    monkeypatch.setattr(
        beads_base, "capture_beads_ref",
        lambda _: VcsRef(ChangeMedium.BEADS, "new"),
    )
    monkeypatch.setattr(beads_base, "build_beads_delta", lambda *_:
        SimpleNamespace(
            summary="Kriterium geändert",
            issues=[SimpleNamespace(issue_id="x-1")],
        )
    )


@pytest.mark.parametrize("reason", [
    "agent_failed", "escalation.worker_attempts_exhausted",
])
def test_pending_operation_takes_retry_authorization(
    tmp_path, project, monkeypatch, reason,
):
    writing_mock(monkeypatch, metered=True)
    path = profile(tmp_path, project)
    with monkeypatch.context() as setup:
        if reason == "agent_failed":
            setup.setattr(MockAnswers, "ask", _fail_agent)
        else:
            path.write_text(
                path.read_text() + "\n[flow_limits]\n"
                "worker_attempts=1\n"
            )
            original = PackageRunner.start

            def start_at_worker_limit(self, data, **kwargs):
                return original(self, {**data, "attempts": 1}, **kwargs)

            setup.setattr(PackageRunner, "start", start_at_worker_limit)
        document = start(tmp_path, path)

    assert document["status"] == "paused_interactive"
    assert document["state"] == "implement"
    assert "commands" not in document
    run = store(tmp_path)
    halt = next(
        row for row in reversed(run.load_events())
        if row["region"] == "halt"
    )
    assert halt["event"] == reason
    record = run.load_record()
    assert record["status"] == "paused_interactive"
    assert record["pending"] is not None
    line = record["line"]
    continued(tmp_path, "--answer", "Erneut versuchen")
    first = next(row for row in run.load_events() if row["line"] > line)
    assert (first["region"], first["event"]) == (
        "halt", "retry_authorized",
    )


def _fail_agent(self, _request):
    self.last_result = TurnResult(
        TurnStatus.NONZERO_EXIT, 1, "", "", (), 1.0,
        error="Agentenfehler",
    )
    raise AgentTurnError(self.last_result)


@pytest.mark.parametrize(("answer", "message"), [
    (None, "Antwort fehlt"), ("", "Antwort ist leer"),
])
def test_missing_or_empty_release_names_full_resume_command(
    tmp_path, refused, answer, message,
):
    run, _ = refused
    before = _files(run)
    args = [] if answer is None else ["--answer", answer]
    result = invoke(tmp_path, "resume", "r7", *args)
    assert result.exit_code == 2, result.output
    assert (
        f"Antwort in implement.review.$: {message}\n"
        f"Fortsetzen mit:\n{COMMAND}"
    ) in result.stderr
    assert _files(run) == before
