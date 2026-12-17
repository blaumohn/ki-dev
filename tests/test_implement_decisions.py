"""Entscheidung im Paket-Pfad: Ereignis und bestätigter Beads-Stand.

Freitextantworten an den Umsetzer entfallen (Bead-Entscheidung).
Alte Freitextentscheidungen, gespeicherte Auftragskopien und der
AC-alt/neu-Prompt entfallen. Kriterien werden aus dem Bead gelesen.
Ein Abgleich nimmt nach dem neuen CLI-Vertrag keine Beads-Option an;
die Bestätigung erfolgt getrennt bei resume.
"""

import json
from dataclasses import replace

import pytest

from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.ops.git.support import BeadsDrift
from ki_dev.runner import cli
from tests.test_review_findings import _core
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_resume import start, store
from tests.test_runner_history_human import (
    _agents,
    _bead_change,
    _continue,
)

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)

OLD = "1. [error] Version prüfen\n2. test_version.py bleibt unverändert"
NEW = (
    "1. [error] Version prüfen\n2. Zweite Assertion anpassen\n"
    "3. Regressionstest ergänzen"
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _prompts(tmp_path, role):
    return [p.read_text() for p in sorted(
        (store(tmp_path).run_dir / "handoffs/turns").glob(
            f"*-{role}.md"
        )
    )]


def test_worker_decision_resumes_in_new_runtime(
    tmp_path, project, monkeypatch,
):
    _agents(monkeypatch, [
        {"event": "blocked", "feedback": "Darf AC2 geändert werden?"},
        {},
    ], [_core()])
    assert start(tmp_path, profile(tmp_path, project))["state"] == (
        "implement.blocked"
    )
    assert _prompts(tmp_path, "review") == []
    assert _continue(
        tmp_path, "--answer", CORRECT,
    )["status"] == "finished"
    prompts = _prompts(tmp_path, "worker")
    assert len(prompts) == 2
    assert '"event":"correct"' not in prompts[1]
    assert len(_prompts(tmp_path, "review")) == 1


def test_changed_bead_reaches_review_worker_and_binding(
    tmp_path, project, monkeypatch,
):
    _agents(monkeypatch, [{}, {}, {}], [
        _core(event="decision", detail="AC2 widerspricht dem Test"),
        _core(event="fix", detail="Regressionstest ergänzen",
              requirement_ref="AC3"),
        _core(),
    ])
    original = cli.read_issue
    criteria = {"text": OLD}
    observed = []
    read = ReviewOps.read

    def recording_read(ops, call, handoff, raw):
        observed.append((handoff.state, call.issue.acceptance_criteria))
        return read(ops, call, handoff, raw)

    monkeypatch.setattr(ReviewOps, "read", recording_read)
    monkeypatch.setattr(cli, "read_issue", lambda *args: replace(
        original(*args), acceptance_criteria=criteria["text"],
    ))
    assert start(tmp_path, profile(tmp_path, project))["state"] == (
        "implement.decision"
    )
    criteria["text"] = NEW
    _bead_change(tmp_path, monkeypatch, "AC2 geändert")
    assert _continue(
        tmp_path, "--answer", CORRECT,
        "--accept-beads", "new",
    )["status"] == "finished"
    assert observed == [
        ("implement", OLD),
        ("implement.review", OLD),
        ("implement.decision", NEW),
        ("implement.correction", NEW),
        ("implement.review", NEW),
        ("implement.correction", NEW),
        ("implement.review", NEW),
    ]
    # AC3 existiert erst nach der Änderung; die Antwortbindung muss
    # deshalb den neu gelesenen Bead verwenden.
    verdicts = [
        store(tmp_path).load_artifact(op)["result"].get(
            "update", {}
        ).get("verdict")
        for op in store(tmp_path).artifact_ids()
    ]
    assert any(verdict and verdict["event"] == "fix"
               and verdict["requirement_ref"] == "AC3"
               for verdict in verdicts)


def test_resume_without_decision_keeps_waiting(
    tmp_path, project, monkeypatch,
):
    _agents(monkeypatch, [{}], [
        _core(event="decision", detail="Offene Frage"),
    ])
    start(tmp_path, profile(tmp_path, project))
    count = len(_prompts(tmp_path, "review"))
    assert _continue(tmp_path)["status"] == "awaiting_input"
    assert len(_prompts(tmp_path, "review")) == count
    assert store(tmp_path).load_record()["state"] == (
        "implement.decision"
    )


@pytest.mark.parametrize("answer", [None, CORRECT])
def test_bead_change_moves_beads_boundaries_of_the_run(
    tmp_path, project, monkeypatch, answer,
):
    _agents(monkeypatch, [{}, {}], [
        _core(event="decision", detail="Offene Frage"), _core(),
    ])
    start(tmp_path, profile(tmp_path, project))
    _bead_change(tmp_path, monkeypatch)
    run_store = store(tmp_path)
    record = run_store.load_record()
    base = record["data"]["run_base"]
    for name in ("round_base", "reviewed_refs"):
        record["data"][name] = base.copy()
    run_store.save_record(record)
    options = [] if answer is None else ["--answer", answer]
    result = _continue(
        tmp_path, "--accept-beads", "new", *options,
    )
    assert result["status"] == (
        "awaiting_input" if answer is None else "finished"
    )
    data = run_store.load_record()["data"]
    assert data["run_base"]["beads"]["value"] == "new"
    assert data["run_base"]["git"] == base["git"]
    if answer is None:
        for name in ("round_base", "reviewed_refs"):
            assert data[name]["beads"]["value"] == "new"
            assert data[name]["git"] == base["git"]
    proof = run_store.run_dir / "handoff/beads-accepted-new.json"
    assert json.loads(proof.read_text()) == {
        "base": "old", "result": "new", "summary": "Kriterien",
    }


def test_changed_beads_start_no_agent_without_confirmation(
    tmp_path, project, monkeypatch,
):
    _agents(monkeypatch, [{}, {}], [
        _core(event="decision", detail="Offene Frage"), _core(),
    ])
    start(tmp_path, profile(tmp_path, project))
    _bead_change(tmp_path, monkeypatch, "+ Added: neuer Bead")
    before = store(tmp_path).record_path.read_bytes()
    prompts = _prompts(tmp_path, "worker")
    for options in ((), ("--accept-beads", "wrong")):
        result = invoke(
            tmp_path, "resume", "r7", "--answer",
            CORRECT, *options,
        )
        assert result.exit_code == 2, result.output
        assert "+ Added: neuer Bead" in result.output
        assert "--accept-beads new" in result.output
        assert store(tmp_path).record_path.read_bytes() == before
        assert _prompts(tmp_path, "worker") == prompts
    assert _continue(
        tmp_path, "--answer", CORRECT,
        "--accept-beads", "new",
    )["status"] == "finished"


def test_refused_freeze_halts_and_answer_retries_it(
    tmp_path, project, monkeypatch,
):
    class OnceRefusing(StaticFinalizer):
        refused = False

        def freeze(self, **kwargs):
            if not self.refused:
                self.refused = True
                raise BeadsDrift("Beads-Stand abweichend")
            return super().freeze(**kwargs)

    read_issue = cli.read_issue
    monkeypatch.setattr(cli, "read_issue", lambda *args: replace(
        read_issue(*args), parent_ids=("x-2",),
    ))
    finalizer = OnceRefusing()
    monkeypatch.setattr(cli, "_finalizer", lambda _: finalizer)
    _agents(monkeypatch, [{}], [_core()])
    halted = start(tmp_path, profile(tmp_path, project))
    assert halted["status"] == "stopped"
    assert "Beads-Stand abweichend" in halted["reason"]
    _bead_change(tmp_path, monkeypatch, issue_id="x-2")
    assert _continue(
        tmp_path, "--accept-beads", "new",
    )["status"] == "finished"
    assert len(_prompts(tmp_path, "worker")) == 1
    assert len(_prompts(tmp_path, "review")) == 1
