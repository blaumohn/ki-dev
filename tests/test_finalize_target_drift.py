"""Zielreferenz driftet während des Laufs: Halt nennt reverify, reverify
setzt neu auf und prüft gegen den neuen Stand neu."""

import json

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import ChangeMedium, VcsRef, step_delta
from ki_dev.ops.git import finalizer as git_finalizer
from ki_dev.ops.git.finalizer import (
    RepositoryFinalizer,
    StaticFinalizer,
)
from ki_dev.runner import beads_base, cli
from tests.test_package_runner_finalize import data, make_runner
from tests.test_repository_finalization import _git
from tests.test_runner_cli_package import invoke
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import (
    continued,
    profile,
    start,
    store,
)

REVERIFY = '{"event": "reverify"}'


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def drifted_run(tmp_path, project, monkeypatch, foreign):
    """Lauf bis zum Halt nach verify; während des Reviews erhält das
    Ziel einen fremden Commit mit ``foreign`` (Datei → Inhalt)."""
    (project / ".gitignore").write_text(".local/\n")
    _git(project, "add", "-A")
    _git(project, "commit", "-qm", "Projekt")
    target = tmp_path / "target"
    _git(project, "worktree", "add", "-qb", "target", str(target))

    def capture(_repo):
        return VcsRef(ChangeMedium.BEADS, "beads-1")

    monkeypatch.setattr(cli, "beads_store_exists", lambda _: True)
    for module in (step_delta, git_finalizer, beads_base):
        monkeypatch.setattr(module, "capture_beads_ref", capture)
    monkeypatch.setattr(
        cli, "_finalizer", lambda _: RepositoryFinalizer(
            target, "refs/heads/target", "Ergebnis",
        ),
    )
    ask = MockAnswers.ask
    calls = []

    def answer(agent, request):
        calls.append(request)
        if len(calls) == 1:
            (project / "result.txt").write_text("Ergebnis\n")
        else:
            for name, text in foreign.items():
                (target / name).write_text(text)
            _git(target, "add", "-A")
            _git(target, "commit", "-qm", "Fremder Commit")
        return ask(agent, request)

    monkeypatch.setattr(MockAnswers, "ask", answer)
    document = start(tmp_path, profile(tmp_path, project))
    assert document["status"] == "paused_interactive"
    assert document["state"] == "implement.verify_drift"
    assert document["reason"] == "escalation.final_verification_failed"
    assert len(calls) == 2
    return target, _git(target, "rev-parse", "HEAD")


def test_reverify_rebases_rechecks_and_integrates(
    tmp_path, project, monkeypatch,
):
    target, foreign = drifted_run(
        tmp_path, project, monkeypatch, {"fremd.txt": "Fremd\n"},
    )

    status = invoke(tmp_path, "status", "r7")
    assert status.exit_code == 0, status.output
    hints = json.loads(status.stdout)
    assert hints["answers"] == ["reverify"]
    assert hints["commands"] == [
        f"ki-dev -f implement resume r7 --answer '{REVERIFY}'"
    ]

    _, document = continued(tmp_path, "--answer", REVERIFY)
    assert document["status"] == "finished"
    assert document["state"] == "finished"
    head = _git(target, "rev-parse", "HEAD")
    assert _git(target, "rev-parse", "HEAD^") == foreign
    assert (target / "result.txt").read_text() == "Ergebnis\n"
    assert (target / "fremd.txt").read_text() == "Fremd\n"
    record = store(tmp_path).load_record()
    assert record["data"]["final"]["final_commit"] == head
    events = [row["event"] for row in store(tmp_path).load_events()
              if row["region"] == "ablauf"]
    tail = events[events.index("reverify"):]
    assert tail == [
        "reverify", "rebased", "checks_passed", "frozen",
        "history_finalized", "final_ok", "integrated",
    ]
    # Kein neues Review: die Dateien des Laufs und des Ziels sind
    # disjunkt.
    assert events.count("PASS") == 1


def test_conflict_on_same_file_halts_without_integration(
    tmp_path, project, monkeypatch,
):
    target, foreign = drifted_run(
        tmp_path, project, monkeypatch, {"result.txt": "Fremd\n"},
    )
    source_head = _git(project, "rev-parse", "HEAD")

    _, document = continued(tmp_path, "--answer", REVERIFY)
    assert document["status"] == "paused_interactive"
    assert document["state"] == "implement.verify_drift"
    assert document["reason"] == "escalation.final_verification_failed"
    detail = store(tmp_path).load_record()["data"]["escalation_detail"]
    assert detail == (
        "Neu aufsetzen nicht möglich: Konflikt mit der neuen "
        "Zielreferenz in: result.txt"
    )
    assert _git(target, "rev-parse", "HEAD") == foreign
    assert (target / "result.txt").read_text() == "Fremd\n"
    assert _git(project, "rev-parse", "HEAD") == source_head
    assert "integration" not in store(tmp_path).load_record()["data"]


@pytest.mark.parametrize("answer", [
    '{"event": "final_ok"}', '{"event": "answer"}',
])
def test_final_ok_answer_is_rejected_in_halt(
    tmp_path, project, monkeypatch, answer,
):
    target, foreign = drifted_run(
        tmp_path, project, monkeypatch, {"fremd.txt": "Fremd\n"},
    )
    before = store(tmp_path).record_path.read_bytes()

    result = invoke(tmp_path, "resume", "r7", "--answer", answer)
    assert result.exit_code != 0
    assert REVERIFY in result.output
    assert store(tmp_path).record_path.read_bytes() == before
    assert _git(target, "rev-parse", "HEAD") == foreign


def test_source_drift_keeps_halt_without_reverify(tmp_path):
    run = make_runner(tmp_path, StaticFinalizer(fail_verify=True))
    result = run.start(data(), "implement.review")
    assert result["status"] == "paused_interactive"
    assert result["state"] == "implement.verify"
    assert result["reason"] == "escalation.final_verification_failed"
    note = sorted((run.store.run_dir / "handoffs").glob("*.json"))[-1]
    assert "output_schema" not in json.loads(note.read_text())


def test_reverify_refuses_source_changed_after_pass(
    tmp_path, project, monkeypatch,
):
    target, foreign = drifted_run(
        tmp_path, project, monkeypatch, {"fremd.txt": "Fremd\n"},
    )
    (project / "result.txt").write_text("Ungeprüft\n")
    _git(project, "commit", "-qam", "Nach PASS")

    _, document = continued(tmp_path, "--answer", REVERIFY)
    assert document["state"] == "error"
    assert "nach PASS gedriftet" in document["reason"]
    assert _git(target, "rev-parse", "HEAD") == foreign
    assert "integration" not in store(tmp_path).load_record()["data"]
