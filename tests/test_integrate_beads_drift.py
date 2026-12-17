"""Beads-Drift nach dem Einfrieren: fremde Vorgänge werden übernommen
und genannt; Vorgänge der Lesemenge halten fortsetzbar, und
``resume --accept-beads`` verschiebt den eingefrorenen Stand."""

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import ChangeMedium, VcsRef, step_delta
from ki_dev.deltas.contract import BeadsDelta, BeadsIssueChange
from ki_dev.ops.git import beads_check
from ki_dev.ops.git import finalizer as git_finalizer
from ki_dev.ops.git.finalizer import RepositoryFinalizer
from ki_dev.run_store import RunStore
from ki_dev.runner import beads_base, cli
from tests.test_repository_finalization import _git, _refs
from tests.test_repository_finalization import (
    finalization_repo as finalization_fixture,
)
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


@pytest.fixture
def repo(tmp_path, monkeypatch):
    return finalization_fixture.__wrapped__(tmp_path, monkeypatch)


def _delta_of(changed_id):
    def delta(_root, boundary):
        return BeadsDelta(
            boundary, (BeadsIssueChange(changed_id, "modified"),),
            f"Geändert: {changed_id}",
        )
    return delta


def _frozen_then_drift(repo, monkeypatch, changed_id, read_set):
    """Eingefroren bei ``dolt-base``; danach ändert sich ``changed_id``
    und der Stand ist ``dolt-new``."""
    target, source, base, reviewed, finalizer = repo
    frozen = finalizer.freeze(
        source=source, run_id="run-1", base_refs=_refs(base),
        reviewed_refs=_refs(reviewed), beads_read_set=read_set,
    )
    final = finalizer.finalize_history(frozen)
    monkeypatch.setattr(
        git_finalizer, "capture_beads_ref",
        lambda _repo: VcsRef(ChangeMedium.BEADS, "dolt-new"),
    )
    monkeypatch.setattr(
        beads_check, "build_beads_delta", _delta_of(changed_id),
    )
    return frozen, final


def test_freeze_records_read_set(repo):
    _, source, base, reviewed, finalizer = repo
    frozen = finalizer.freeze(
        source=source, run_id="run-1", base_refs=_refs(base),
        reviewed_refs=_refs(reviewed), beads_read_set=["x-1", "x-2"],
    )
    assert frozen["beads_read_set"] == ["x-1", "x-2"]
    assert finalizer.freeze(
        source=source, run_id="run-1", base_refs=_refs(base),
        reviewed_refs=_refs(reviewed),
    )["beads_read_set"] is None


def test_unchanged_beads_name_no_foreign_issue(repo, monkeypatch):
    _, source, base, reviewed, finalizer = repo
    frozen = finalizer.freeze(
        source=source, run_id="run-1", base_refs=_refs(base),
        reviewed_refs=_refs(reviewed), beads_read_set=["x-1"],
    )

    def no_delta(*_args):
        raise AssertionError("ohne Drift kein Beads-Delta")

    monkeypatch.setattr(beads_check, "build_beads_delta", no_delta)
    final = finalizer.finalize_history(frozen)
    result = finalizer.integrate(frozen, final)
    assert result["ok"] is True
    assert result["foreign_beads"] == []


def test_foreign_drift_after_freeze_is_integrated(repo, monkeypatch):
    target = repo[0]
    finalizer = repo[4]
    frozen, final = _frozen_then_drift(
        repo, monkeypatch, "x-9", ["x-1", "x-2"],
    )
    verified = finalizer.verify(frozen, final)
    assert verified["ok"] is True
    assert verified["foreign_beads"] == ["x-9"]
    result = finalizer.integrate(frozen, final)
    assert result["ok"] is True
    assert result["foreign_beads"] == ["x-9"]
    assert _git(target, "rev-parse", "HEAD") == final["final_commit"]


@pytest.mark.parametrize("read_set,changed_id", [
    (["x-1", "x-2"], "x-1"),
    (["x-1", "x-2"], "x-2"),
    (None, "x-9"),
    ("missing", "x-9"),
])
def test_read_set_drift_or_missing_read_set_halts(
    repo, monkeypatch, read_set, changed_id,
):
    target, base, finalizer = repo[0], repo[2], repo[4]
    frozen, final = _frozen_then_drift(
        repo, monkeypatch, changed_id,
        None if read_set == "missing" else read_set,
    )
    if read_set == "missing":
        del frozen["beads_read_set"]
    for result in (
        finalizer.verify(frozen, final),
        finalizer.integrate(frozen, final),
    ):
        assert result["ok"] is False
        assert changed_id in result["detail"]
        assert result["detail"].endswith(
            "Fortsetzen mit: resume RUN --accept-beads dolt-new"
        )
    assert _git(target, "rev-parse", "HEAD") == base


def test_invalid_read_set_is_reported_with_field(repo, monkeypatch):
    finalizer = repo[4]
    frozen, final = _frozen_then_drift(repo, monkeypatch, "x-9", None)
    frozen["beads_read_set"] = "x-1"
    result = finalizer.integrate(frozen, final)
    assert result == {
        "ok": False,
        "detail": (
            "Finalisierungsnachweis mit ungültigem beads_read_set"
        ),
    }


def _run(tmp_path, project, monkeypatch, changed_id, switch):
    """Lauf mit echtem Git und echtem RepositoryFinalizer; die externe
    Beads-DB ist kontrolliert. ``switch`` legt fest, wann der Stand von
    ``old`` auf ``new`` wechselt."""
    (project / ".gitignore").write_text(".local/\n")
    _git(project, "add", "-A")
    _git(project, "commit", "-qm", "Projekt")
    target = tmp_path / "target"
    _git(project, "worktree", "add", "-qb", "target", str(target))
    current = {"ref": "old"}

    def capture(_repo):
        return VcsRef(ChangeMedium.BEADS, current["ref"])

    monkeypatch.setattr(cli, "beads_store_exists", lambda _: True)
    for module in (step_delta, git_finalizer, beads_base):
        monkeypatch.setattr(module, "capture_beads_ref", capture)
    for module in (beads_check, beads_base):
        monkeypatch.setattr(
            module, "build_beads_delta", _delta_of(changed_id),
        )
    monkeypatch.setattr(
        cli, "_finalizer", lambda _: RepositoryFinalizer(
            target, "refs/heads/target", "Ergebnis",
        ),
    )
    ask = MockAnswers.ask

    def answer(agent, request):
        (project / "result.txt").write_text("Ergebnis\n")
        return ask(agent, request)

    monkeypatch.setattr(MockAnswers, "ask", answer)
    switch(monkeypatch, current)
    document = start(tmp_path, profile(tmp_path, project))
    read_set = store(tmp_path).load_record()["data"]["task"][
        "beads_read_set"
    ]
    assert "x-1" in read_set
    assert "x-9" not in read_set
    return target, document


def after_freeze(monkeypatch, current):
    write = RunStore.write_artifact

    def write_and_switch(run_store, operation_id, artifact):
        write(run_store, operation_id, artifact)
        if "reviewed_tree" in artifact.get("result", {}):
            current["ref"] = "new"

    monkeypatch.setattr(RunStore, "write_artifact", write_and_switch)


def after_verify(monkeypatch, current):
    verify = RepositoryFinalizer.verify

    def verify_and_switch(self, frozen, final):
        result = verify(self, frozen, final)
        current["ref"] = "new"
        return result

    monkeypatch.setattr(
        RepositoryFinalizer, "verify", verify_and_switch,
    )


def _events(tmp_path):
    return [row["event"] for row in store(tmp_path).load_events()
            if row["region"] == "ablauf"]


def _assert_integrated(tmp_path, target, document):
    assert document["status"] == "finished"
    assert document["state"] == "finished"
    data = store(tmp_path).load_record()["data"]
    assert _git(target, "rev-parse", "HEAD") == (
        data["final"]["final_commit"]
    )
    assert "finalization_error" not in _events(tmp_path)
    return data


def _refused_without_accept(tmp_path):
    before = store(tmp_path).record_path.read_bytes()
    for options in ((), ("--accept-beads", "wrong")):
        result = invoke(tmp_path, "resume", "r7", *options)
        assert result.exit_code == 2
        assert "--accept-beads new" in result.output
        assert store(tmp_path).record_path.read_bytes() == before


def test_foreign_drift_after_freeze_integrates_and_is_noted(
    tmp_path, project, monkeypatch,
):
    target, document = _run(
        tmp_path, project, monkeypatch, "x-9", after_freeze,
    )
    data = _assert_integrated(tmp_path, target, document)
    assert data["frozen"]["reviewed_beads_commit"] == "old"
    assert data["integration"]["foreign_beads"] == ["x-9"]
    history = invoke(tmp_path, "history", "r7")
    assert history.exit_code == 0, history.output
    assert "Fremde Vorgänge nach dem Einfrieren geändert: x-9" in (
        history.stdout
    )


def test_read_set_drift_halts_integrate_and_accept_resumes(
    tmp_path, project, monkeypatch,
):
    target, document = _run(
        tmp_path, project, monkeypatch, "x-1", after_verify,
    )
    assert document["status"] == "paused_interactive"
    assert document["state"] == "implement.integrate"
    assert document["reason"] == "escalation.integration_failed"
    integration = store(tmp_path).load_record()["data"]["integration"]
    assert integration["ok"] is False
    assert "x-1" in integration["detail"]
    assert integration["detail"].endswith(
        "Fortsetzen mit: resume RUN --accept-beads new"
    )
    assert "finalization_error" not in _events(tmp_path)
    assert _git(target, "rev-parse", "HEAD") != (
        store(tmp_path).load_record()["data"]["final"]["final_commit"]
    )
    _refused_without_accept(tmp_path)

    _, document = continued(tmp_path, "--accept-beads", "new")
    data = _assert_integrated(tmp_path, target, document)
    assert data["frozen"]["reviewed_beads_commit"] == "new"
    assert _events(tmp_path)[-2:] == [
        "integration_failed", "integrated",
    ]


def test_read_set_drift_halts_verify_and_accept_resumes(
    tmp_path, project, monkeypatch,
):
    target, document = _run(
        tmp_path, project, monkeypatch, "x-1", after_freeze,
    )
    assert document["status"] == "paused_interactive"
    assert document["state"] == "implement.verify"
    assert document["reason"] == "escalation.final_verification_failed"
    assert "finalization_error" not in _events(tmp_path)
    _refused_without_accept(tmp_path)

    _, document = continued(tmp_path, "--accept-beads", "new")
    data = _assert_integrated(tmp_path, target, document)
    assert data["frozen"]["reviewed_beads_commit"] == "new"
    assert _events(tmp_path)[-3:] == [
        "final_mismatch", "final_ok", "integrated",
    ]


def integration_refused(switch_ref):
    """Integration scheitert aus anderem Grund als Beads-Drift; mit
    ``switch_ref`` ändert sich danach ein fremder Vorgang."""
    def switch(monkeypatch, current):
        def integrate(_self, _frozen, _final):
            if switch_ref:
                current["ref"] = "new"
            return {"ok": False, "detail": "Zielzweig gesperrt"}

        monkeypatch.setattr(RepositoryFinalizer, "integrate", integrate)
    return switch


@pytest.mark.parametrize("foreign,accepted", [
    (False, "old"),
    (True, "wrong"),
])
def test_accept_beads_without_acceptance_does_not_replace_answer(
    tmp_path, project, monkeypatch, foreign, accepted,
):
    _, document = _run(
        tmp_path, project, monkeypatch, "x-9",
        integration_refused(foreign),
    )
    assert document["status"] == "paused_interactive"
    assert document["reason"] == "escalation.integration_failed"
    before = store(tmp_path).record_path.read_bytes()
    result = invoke(
        tmp_path, "resume", "r7", "--accept-beads", accepted,
    )
    assert result.exit_code == 2
    assert "Lauf wartet auf eine Antwort: --answer" in result.output
    assert "--accept-beads" not in result.output
    assert store(tmp_path).record_path.read_bytes() == before
    run_dir = store(tmp_path).run_dir
    # Die fremde Drift wurde geprüft, aber nicht übernommen.
    assert bool(list(run_dir.rglob("*beads-ignored-new*"))) is foreign
    assert not list(run_dir.rglob("*beads-accepted-*"))
