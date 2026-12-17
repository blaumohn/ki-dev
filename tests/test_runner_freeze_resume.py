"""Beads-Änderungen beim Freeze: Halt und bestätigte Fortsetzung."""

from dataclasses import replace

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import ChangeMedium, VcsRef, step_delta
from ki_dev.deltas.contract import BeadsDelta, BeadsIssueChange
from ki_dev.ops.git import beads_check
from ki_dev.ops.git import finalizer as git_finalizer
from ki_dev.ops.git.finalizer import RepositoryFinalizer
from ki_dev.run_store import RunStore
from ki_dev.runner import beads_base, cli
from ki_dev.runner.package import PackageRunner
from tests.test_repository_finalization import _git
from tests.test_runner_cli_package import invoke
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import (
    continued,
    profile,
    start,
    store,
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


@pytest.mark.parametrize("own_bead", [False, True])
@pytest.mark.parametrize("change_at", ["preflight", "review"])
@pytest.mark.parametrize("interrupt_at", [
    None, "prepared", "started", "artifact",
])
def test_freeze_halt_and_confirmed_resume(
    tmp_path, project, monkeypatch, own_bead, change_at, interrupt_at,
):
    # Git und Finalisierung laufen echt; nur die gemeinsame externe
    # Beads-Datenbank und die Agentenantworten sind kontrolliert.
    (project / ".gitignore").write_text(".local/\n")
    _git(project, "add", "-A")
    _git(project, "commit", "-qm", "Projekt")
    target = tmp_path / "target"
    _git(project, "worktree", "add", "-qb", "target", str(target))
    current = {"ref": "old"}
    calls = []

    def capture(_repo):
        return VcsRef(ChangeMedium.BEADS, current["ref"])

    monkeypatch.setattr(cli, "beads_store_exists", lambda _: True)
    monkeypatch.setattr(step_delta, "capture_beads_ref", capture)
    monkeypatch.setattr(git_finalizer, "capture_beads_ref", capture)
    monkeypatch.setattr(beads_base, "capture_beads_ref", capture)
    monkeypatch.setattr(
        beads_base, "build_beads_delta",
        lambda _root, boundary: BeadsDelta(
            boundary,
            (BeadsIssueChange(
                "x-1" if own_bead else "x-2", "modified",
            ),),
            "Auftrag geändert",
        ),
    )
    monkeypatch.setattr(
        beads_check, "build_beads_delta",
        beads_base.build_beads_delta,
    )
    monkeypatch.setattr(
        cli, "_finalizer", lambda _: RepositoryFinalizer(
            target, "refs/heads/target", "Ergebnis",
        ),
    )
    read_issue = cli.read_issue
    monkeypatch.setattr(cli, "read_issue", lambda *args: replace(
        read_issue(*args), parent_ids=("x-2",),
        title="Neuer Auftrag" if own_bead and current["ref"] == "new"
        else "Auftrag",
    ))
    ask = MockAnswers.ask

    def answer(agent, request):
        calls.append(request)
        if len(calls) == 1:
            (project / "result.txt").write_text("Ergebnis\n")
            if change_at == "preflight" and interrupt_at != "artifact":
                current["ref"] = "new"
        elif interrupt_at != "artifact":
            current["ref"] = "new"
        return ask(agent, request)

    monkeypatch.setattr(MockAnswers, "ask", answer)
    path = profile(tmp_path, project, review_count=2 if own_bead else 1)
    if interrupt_at is None:
        document = start(tmp_path, path)
        assert document["status"] == "stopped"
        assert document["state"] == "implement.freeze"
        assert "--accept-beads new" in document["reason"]
    else:
        with monkeypatch.context() as interruption:
            interrupt_freeze(interruption, interrupt_at, current)
            result = invoke(
                tmp_path, "start", "x-1", "--profile", str(path),
                "--run-id", "r7",
            )
            assert result.exit_code == 1
            assert str(result.exception) == "Freeze unterbrochen"
        record = store(tmp_path).load_record()
        assert record["status"] == "running"
        assert record["state"] == "implement.freeze"
    assert len(calls) == 2
    assert not any(row["event"] == "finalization_error"
                   for row in store(tmp_path).load_events())
    before = store(tmp_path).record_path.read_bytes()
    for options in ((), ("--accept-beads", "wrong")):
        result = invoke(tmp_path, "resume", "r7", *options)
        assert result.exit_code == 2
        assert "--accept-beads new" in result.output
        assert store(tmp_path).record_path.read_bytes() == before
        assert len(calls) == 2
    _, document = continued(tmp_path, "--accept-beads", "new")
    assert document["status"] == "finished"
    assert document["state"] == "finished"
    assert len(calls) == (3 if own_bead else 2)
    assert (target / "result.txt").read_text() == "Ergebnis\n"
    record = store(tmp_path).load_record()
    assert _git(target, "rev-parse", "HEAD") == (
        record["data"]["final"]["final_commit"]
    )
    if own_bead:
        assert "Neuer Auftrag" in calls[-1].prompt
    events = [row["event"] for row in store(tmp_path).load_events()
              if row["region"] == "ablauf"]
    assert events.count("PASS") == (2 if own_bead else 1)
    assert events.count("checks_passed") == (2 if own_bead else 1)


def interrupt_freeze(monkeypatch, interrupt_at, current):
    save = PackageRunner._save
    write = RunStore.write_artifact

    def save_and_interrupt(run):
        save(run)
        if (run.state == "implement.freeze"
                and interrupt_at in run.machine.configuration):
            raise SystemExit("Freeze unterbrochen")

    def write_and_interrupt(run_store, operation_id, artifact):
        write(run_store, operation_id, artifact)
        if (interrupt_at == "artifact"
                and "reviewed_tree" in artifact.get("result", {})):
            current["ref"] = "new"
            raise SystemExit("Freeze unterbrochen")

    if interrupt_at == "artifact":
        # Freeze muss vor dem simulierten Abbruch erfolgreich sein;
        # die Beads-Änderung geschieht nach seinem Ergebnisartefakt.
        current["ref"] = "old"
    monkeypatch.setattr(PackageRunner, "_save", save_and_interrupt)
    monkeypatch.setattr(RunStore, "write_artifact", write_and_interrupt)
