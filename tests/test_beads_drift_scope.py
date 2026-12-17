"""Driftgrenze: gespeicherte Lesemenge statt gemeinsamem Dolt-Commit."""

from dataclasses import replace

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import ChangeMedium, VcsRef, step_delta
from ki_dev.deltas.contract import BeadsDelta, BeadsIssueChange
from ki_dev.ops.context import beads_reader
from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
)
from ki_dev.ops.context.beads_scope import read_set
from ki_dev.ops.git import beads_check
from ki_dev.ops.git import finalizer as git_finalizer
from ki_dev.ops.git.finalizer import RepositoryFinalizer
from ki_dev.runner import beads_base, cli
from ki_dev.runner.history import run_history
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


@pytest.mark.parametrize("change_at", ["freeze", "resume"])
@pytest.mark.parametrize("changed_id", [
    "x-1", "x-2", "x-3", "x-4", "foreign-5", "x-9",
])
def test_drift_uses_start_scope_and_records_foreign_ids(
    tmp_path, project, monkeypatch, change_at, changed_id,
):
    (project / ".gitignore").write_text(".local/\n")
    _git(project, "add", "-A")
    _git(project, "commit", "-qm", "Projekt")
    target = tmp_path / "target"
    _git(project, "worktree", "add", "-qb", "target", str(target))
    current = {"ref": "old"}

    def capture(_repo):
        return VcsRef(ChangeMedium.BEADS, current["ref"])

    def delta(_repo, boundary):
        return BeadsDelta(
            boundary, (BeadsIssueChange(changed_id, "modified"),),
            f"Geändert: {changed_id}",
        )

    monkeypatch.setattr(cli, "beads_store_exists", lambda _: True)
    for module in (step_delta, git_finalizer, beads_base):
        monkeypatch.setattr(module, "capture_beads_ref", capture)
    for module in (beads_check, beads_base):
        monkeypatch.setattr(module, "build_beads_delta", delta)
    monkeypatch.setattr(
        cli, "_finalizer", lambda _: RepositoryFinalizer(
            target, "refs/heads/target", "Ergebnis",
        ),
    )
    original = cli.read_issue

    def read(*args):
        return replace(
            original(*args),
            parent_ids=("x-2", "x-3") if current["ref"] == "old"
            else ("x-9",),
            source_refs=["bd:4#L1-L3", "bd:foreign-5", "docs/a.md"],
        )

    monkeypatch.setattr(cli, "read_issue", read)
    ask = MockAnswers.ask
    calls = []

    def answer(agent, request):
        calls.append(request)
        if (change_at == "resume" and len(calls) >= 2
                and current["ref"] == "old"):
            raise OSError("Kontrollierter Halt vor Review")
        if len(calls) == 1:
            (project / "result.txt").write_text("Ergebnis\n")
        if change_at == "freeze" and len(calls) == 2:
            current["ref"] = "new"
        return ask(agent, request)

    monkeypatch.setattr(MockAnswers, "ask", answer)
    path = profile(
        tmp_path, project, bound=1 if change_at == "resume" else 6,
        review_count=2 if change_at == "freeze" else 1,
    )
    document = start(tmp_path, path)
    expected = ["foreign-5", "x-1", "x-2", "x-3", "x-4"]
    assert store(tmp_path).load_record()["data"]["task"][
        "beads_read_set"
    ] == expected
    if change_at == "resume":
        assert document["status"] == "stopped"
        current["ref"] = "new"
        path.write_text(path.read_text().replace(
            "max_agent_calls = 1", "max_agent_calls = 6",
        ))
        result = invoke(
            tmp_path, "resume", "r7", "--profile", str(path),
        )
        if changed_id != "x-9":
            assert result.exit_code == 2
            assert "--accept-beads new" in result.output
        else:
            assert result.exit_code == 0, result.output
    elif changed_id != "x-9":
        assert document["status"] == "stopped"
        assert "--accept-beads new" in document["reason"]

    if changed_id != "x-9":
        before = store(tmp_path).record_path.read_bytes()
        for options in ((), ("--accept-beads", "wrong")):
            result = invoke(tmp_path, "resume", "r7", *options)
            assert result.exit_code == 2
            assert "--accept-beads new" in result.output
            assert store(tmp_path).record_path.read_bytes() == before
        continued(
            tmp_path, "--accept-beads", "new", "--profile", str(path),
        )
    record = store(tmp_path).load_record()
    assert record["status"] == "finished"
    assert record["data"]["task"]["beads_read_set"] == expected
    assert (target / "result.txt").read_text() == "Ergebnis\n"
    if changed_id == "x-9":
        history = "\n".join(run_history(store(tmp_path)))
        assert "Fremde Vorgänge geändert: x-9" in history


def test_reader_keeps_all_parents_of_the_chain(tmp_path, monkeypatch):
    def section(text):
        return {"handoff": {"parent_context": text}}

    rows = {
        "x-1": {"id": "x-1", "title": "T", "description": "D",
                "dependencies": [
                    {"id": "x-2", "dependency_type": "parent-child"},
                ]},
        "x-2": {"id": "x-2", "issue_type": "task",
                "metadata": section("Teil"), "dependencies": [
                    {"id": "x-3", "dependency_type": "parent-child"},
                ]},
        "x-3": {"id": "x-3", "issue_type": "epic",
                "metadata": section("Ziel")},
    }
    monkeypatch.setattr(
        beads_reader, "_read_raw", lambda bead_id, _: rows[bead_id],
    )
    issue = beads_reader.read_issue("x-1", tmp_path)
    assert issue.parent_context == (("x-3", "Ziel"), ("x-2", "Teil"))
    assert read_set(issue) == ["x-1", "x-2", "x-3"]


@pytest.mark.parametrize("refs", [[], "bd:4", [7], [""]])
def test_invalid_source_refs_fail_instead_of_omitting_sources(refs):
    issue = BeadInput(
        id="x-1", title="T", description="D", source_refs=refs,
    )
    with pytest.raises(BeadInputInvalidError, match="source_refs"):
        read_set(issue)
