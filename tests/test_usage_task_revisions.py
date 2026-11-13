from __future__ import annotations

import inspect

import pytest

from ki_dev.flow_ops.implement.cli import (
    resume_run,
    start_run,
)
from ki_dev.run_store import RunStore
from ki_dev.runner.safety import CallLedger
from tests.test_usage_task_config import (
    BINDING,
    TURN_TOKENS,
    _agent_builder,
    _agent_reviewer,
    _config,
    _patch_runtime,
    _sessions,
)


def test_changed_revision_is_a_new_run_not_a_manifest_rewrite(
    monkeypatch, tmp_path
):
    """Entscheidung B: kein Ueberschreiben, kein Resume-Wechsel."""
    _patch_runtime(monkeypatch, _agent_builder)
    runs = tmp_path / "runs"
    start_run(
        _config(tmp_path, usage_task=BINDING),
        run_id="run-a",
        runs_dir=runs,
    )
    with pytest.raises(Exception, match="existiert|widerspricht"):
        start_run(
            _config(
                tmp_path,
                usage_task={**BINDING, "task_revision": "rev-2"},
            ),
            run_id="run-a",
            runs_dir=runs,
        )
    assert (
        RunStore(runs, "run-a").load_manifest()["usage_task"]
        == BINDING
    )
    # Resume kennt keinen Revisionspfad (nur ID, Antwort, Abgleich).
    assert not {"usage_task", "task_revision"} & set(
        inspect.signature(resume_run).parameters
    )



def test_revision_change_via_new_run_keeps_family_cumulative(
    monkeypatch, tmp_path
):
    runs = tmp_path / "runs"
    rev2 = {**BINDING, "task_revision": "rev-2"}
    _patch_runtime(
        monkeypatch,
        lambda: _agent_builder("build-a"),
        _agent_reviewer("review-a"),
    )
    start_run(
        _config(tmp_path, usage_task=BINDING),
        run_id="run-a",
        runs_dir=runs,
    )
    a_before = CallLedger(RunStore(runs, "run-a")).usage_report()
    manifest_a = RunStore(runs, "run-a").load_manifest()

    # Neuer Lauf: neue Bau- und Review-Sitzungen (Entscheidung B).
    _patch_runtime(
        monkeypatch,
        lambda: _agent_builder("build-b"),
        _agent_reviewer("review-b"),
    )
    start_run(
        _config(tmp_path, usage_task=rev2),
        run_id="run-b",
        runs_dir=runs,
    )

    # Alter Lauf: Manifest, Calls und Bilanz unveraendert.
    assert RunStore(runs, "run-a").load_manifest() == manifest_a
    a_after = CallLedger(RunStore(runs, "run-a")).usage_report()
    assert a_after == a_before
    assert {c.attribution.task_revision for c in a_after.calls} == {
        "rev-1"
    }
    assert _sessions(a_after) == {
        ("worker", "build-a"),
        ("review", "review-a"),
    }
    assert a_after.total == 2 * TURN_TOKENS

    # Neuer Lauf: eigene run_id, Revision, Sitzungen und Bilanz.
    b_report = CallLedger(RunStore(runs, "run-b")).usage_report()
    assert RunStore(runs, "run-b").load_manifest()["usage_task"] == rev2
    assert {c.run_id for c in b_report.calls} == {"run-b"}
    assert {c.attribution.task_revision for c in b_report.calls} == {
        "rev-2"
    }
    assert _sessions(b_report) == {
        ("worker", "build-b"),
        ("review", "review-b"),
    }
    assert b_report.total == 2 * TURN_TOKENS

    # Familie: kumulativ ueber beide Revisionen, ohne Doppelzaehlung.
    family = CallLedger(RunStore(runs, "run-b")).usage_report(
        family_id=BINDING["family_id"]
    )
    assert {c.run_id for c in family.calls} == {"run-a", "run-b"}
    assert family.total == 4 * TURN_TOKENS
    only_rev2 = CallLedger(RunStore(runs, "run-b")).usage_report(
        family_id=BINDING["family_id"], family_revision="rev-2"
    )
    assert only_rev2.total == 0  # family_revision blieb rev-1



