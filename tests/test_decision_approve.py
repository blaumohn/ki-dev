"""Review-Befund decision: approve übernimmt den geprüften Stand in die
Finalisierung, accept beendet den Lauf ohne Übernahme."""

import json

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import ChangeMedium, VcsRef, step_delta
from ki_dev.ops.git import finalizer as git_finalizer
from ki_dev.ops.git.finalizer import RepositoryFinalizer
from ki_dev.runner import beads_base, cli
from tests.test_repository_finalization import _git
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import continued, store
from tests.test_runner_halt_hint import verdict

APPROVE = '{"event": "approve"}'
ACCEPT = '{"event": "accept"}'


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def decided_run(tmp_path, project, monkeypatch):
    """Lauf bis zum Halt in implement.decision; das Ziel ist ein
    eigener Worktree, dessen HEAD zurückgegeben wird."""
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
        # Nur der Umsetzer schreibt; das Review lässt den Stand stehen.
        calls.append(request)
        if len(calls) == 1:
            (project / "result.txt").write_text("Ergebnis\n")
        return ask(agent, request)

    monkeypatch.setattr(MockAnswers, "ask", answer)
    review = verdict("decision", detail="Abweichung vom Design")
    path = profile(tmp_path, project, review=[review])
    result = invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "r7",
    )
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["state"] == "implement.decision"
    return target, _git(target, "rev-parse", "HEAD")


def test_approve_integrates_reviewed_state(
    tmp_path, project, monkeypatch,
):
    target, before = decided_run(tmp_path, project, monkeypatch)

    status = invoke(tmp_path, "status", "r7")
    assert status.exit_code == 0, status.output
    assert "approve" in json.loads(status.stdout)["answers"]
    assert (
        f"ki-dev -f implement resume r7 --answer '{APPROVE}'"
        in json.loads(status.stdout)["commands"]
    )

    _, document = continued(tmp_path, "--answer", APPROVE)
    assert document["status"] == "finished"
    assert document["state"] == "finished"
    head = _git(target, "rev-parse", "HEAD")
    assert head != before
    assert _git(target, "rev-parse", "HEAD^") == before
    assert (target / "result.txt").read_text() == "Ergebnis\n"
    record = store(tmp_path).load_record()
    assert record["data"]["final"]["final_commit"] == head
    assert any(
        item["answer"] == APPROVE
        for item in record["data"]["resumptions"]
    )
    events = [row["event"] for row in store(tmp_path).load_events()
              if row["region"] == "ablauf"]
    assert events[events.index("approve"):] == [
        "approve", "frozen", "history_finalized", "final_ok",
        "integrated",
    ]


def test_approve_refused_without_full_green_preflight(
    tmp_path, project, monkeypatch,
):
    """Ein Teillauf oder roter Vorlauf hinterlässt keine Tatsache
    full_checks; der Lauf hält mit diesem Stand in decision."""
    target, before = decided_run(tmp_path, project, monkeypatch)
    record = store(tmp_path).load_record()
    record["data"]["facts"] = []
    store(tmp_path).save_record(record)
    root = store(tmp_path).run_dir
    files = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

    result = invoke(tmp_path, "resume", "r7", "--answer", APPROVE)
    assert result.exit_code == 2, result.output
    assert "implement.decision" in result.output
    assert "approve abgewiesen" in result.output
    assert "full_checks" in result.output
    assert files == {
        p: p.read_bytes() for p in root.rglob("*") if p.is_file()
    }
    state = store(tmp_path).load_record()["state"]
    assert state == "implement.decision"
    assert _git(target, "rev-parse", "HEAD") == before


def test_accept_finishes_without_integration(
    tmp_path, project, monkeypatch,
):
    target, before = decided_run(tmp_path, project, monkeypatch)

    _, document = continued(tmp_path, "--answer", ACCEPT)
    assert document["status"] == "finished"
    assert _git(target, "rev-parse", "HEAD") == before
    record = store(tmp_path).load_record()
    assert "final" not in record["data"] or not record["data"]["final"]
    events = [row["event"] for row in store(tmp_path).load_events()
              if row["region"] == "ablauf"]
    assert "integrated" not in events
