"""Revisionen und Sitzungszuordnung über neue Läufe und Fortsetzung."""

import inspect
import json

import pytest

from ki_dev.adapter.mock import MockAnswers
from ki_dev.run_store import RunStoreError
from ki_dev.runner import cli
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.profile import ProfileError
from tests.executor_specs import LOCAL
from tests.test_runner_dispatch import FLOW, _answer
from tests.usage_runner_helpers import (
    BINDING,
    TURN_TOKENS,
    booked_session,
    connect_runner,
    sessions,
    start_profile,
    usage_store,
    write_profile,
)


def test_changed_revision_is_a_new_run(monkeypatch, tmp_path):
    connect_runner(monkeypatch)
    path = write_profile(tmp_path, usage_task=BINDING)
    start_profile(tmp_path, path)
    before = usage_store(tmp_path).load_manifest()
    path = write_profile(
        tmp_path, usage_task={**BINDING, "task_revision": "rev-2"}
    )
    with pytest.raises(RunStoreError, match="existiert"):
        start_profile(tmp_path, path)
    assert usage_store(tmp_path).load_manifest() == before
    data = usage_store(tmp_path).load_record()["data"]
    assert data["usage_task"] == BINDING
    assert not {"usage_task", "task_revision"} & set(
        inspect.signature(cli.resume_run).parameters
    )


def test_revision_change_via_new_run_keeps_family_cumulative(
    monkeypatch, tmp_path
):
    rev2 = {**BINDING, "task_revision": "rev-2"}
    connect_runner(
        monkeypatch,
        lambda: booked_session("build-a", ["done"]),
        lambda: booked_session("review-a", ["PASS"]),
    )
    start_profile(tmp_path, write_profile(tmp_path, usage_task=BINDING))
    a_before = CallLedger(usage_store(tmp_path)).usage_report()
    manifest_a = usage_store(tmp_path).load_manifest()
    connect_runner(
        monkeypatch,
        lambda: booked_session("build-b", ["done"]),
        lambda: booked_session("review-b", ["PASS"]),
    )
    start_profile(
        tmp_path, write_profile(tmp_path, usage_task=rev2), "run-b"
    )
    assert usage_store(tmp_path).load_manifest() == manifest_a
    a_after = CallLedger(usage_store(tmp_path)).usage_report()
    assert a_after == a_before
    assert {c.attribution.task_revision for c in a_after.calls} == {
        "rev-1"
    }
    assert sessions(a_after) == {
        ("worker", "build-a"), ("review", "review-a"),
    }
    assert a_after.total == 2 * TURN_TOKENS
    b_report = CallLedger(usage_store(tmp_path, "run-b")).usage_report()
    assert usage_store(tmp_path, "run-b").load_record()["data"][
        "usage_task"
    ] == rev2
    assert {c.run_id for c in b_report.calls} == {"run-b"}
    assert {c.attribution.task_revision for c in b_report.calls} == {
        "rev-2"
    }
    assert sessions(b_report) == {
        ("worker", "build-b"), ("review", "review-b"),
    }
    assert b_report.total == 2 * TURN_TOKENS
    ledger = CallLedger(usage_store(tmp_path, "run-b"))
    family = ledger.usage_report(family_id=BINDING["family_id"])
    assert {c.run_id for c in family.calls} == {"run-a", "run-b"}
    assert family.total == 4 * TURN_TOKENS
    assert ledger.usage_report(
        family_id=BINDING["family_id"], family_revision="rev-2"
    ).total == 0


def test_resume_keeps_revisions_from_stored_profile(
    monkeypatch, tmp_path
):
    review = MockAnswers(LOCAL, [_answer("decision"), _answer("PASS")])
    build = connect_runner(monkeypatch, review=lambda: review)
    path = write_profile(tmp_path, usage_task=BINDING)
    halt = start_profile(tmp_path, path)
    assert halt["status"] == "awaiting_input"
    store = usage_store(tmp_path)
    manifest = store.load_manifest()
    # Eine Änderung der Datei ersetzt die eingefrorene Bindung nicht.
    write_profile(
        tmp_path, usage_task={**BINDING, "task_revision": "rev-2"}
    )
    answer = json.dumps({
        "attempt": store.load_record()["pending"]["attempt"],
        "event": "correct",
        "decision_text": "Weiter mit Variante B",
    })
    kwargs = {
        "build": build, "read_issue": cli.read_issue,
        "next_step_lines": lambda *_: [], "extra": {}, "skip": {},
    }
    with pytest.raises(ProfileError, match="usage_task: anderer Lauf"):
        cli.resume_run(
            FLOW, store, str(path), answer, None, None, **kwargs
        )
    assert store.load_manifest() == manifest
    done = cli.resume_run(
        FLOW, store, None, answer, None, None, **kwargs
    )
    assert done["status"] == "finished"
    report = CallLedger(store).usage_report(
        family_id=BINDING["family_id"]
    )
    assert len(report.calls) == 2
    assert {
        (c.attribution.task_revision, c.attribution.family_revision)
        for c in report.calls
    } == {(BINDING["task_revision"], BINDING["family_revision"])}
    assert store.load_record()["data"]["usage_task"] == BINDING
    assert store.load_manifest() == manifest
