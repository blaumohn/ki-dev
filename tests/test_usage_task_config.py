"""Aufgabenbindung aus dem Profil bis zur persistierten Bilanz."""

import pytest

from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.profile import (
    ProfileError,
    _validate,
    profile_schema,
)
from tests.usage_runner_helpers import (
    BINDING,
    connect_runner,
    start_profile,
    usage_store,
    write_profile,
)


def test_start_persists_usage_task_from_profile(monkeypatch, tmp_path):
    connect_runner(monkeypatch)
    path = write_profile(tmp_path, usage_task=BINDING)
    assert start_profile(tmp_path, path)["status"] == "finished"
    data = usage_store(tmp_path).load_record()["data"]
    assert data["usage_task"] == BINDING
    assert data["profile"]["usage_task"] == BINDING
    assert usage_store(tmp_path).load_manifest()["profile"]["path"] == (
        str(path)
    )


def test_family_report_bundles_two_runs_from_profile(
    monkeypatch, tmp_path
):
    connect_runner(monkeypatch)
    for run_id, revision in (("run-a", "rev-1"), ("run-b", "rev-2")):
        path = write_profile(
            tmp_path, usage_task={**BINDING, "task_revision": revision}
        )
        start_profile(tmp_path, path, run_id)
    start_profile(tmp_path, write_profile(tmp_path), "run-c")
    ledger = CallLedger(usage_store(tmp_path))
    report = ledger.usage_report(family_id=BINDING["family_id"])
    assert {c.run_id for c in report.calls} == {"run-a", "run-b"}
    assert len(report.calls) == 2
    assert all(c.attribution.complete for c in report.calls)
    assert all(
        c.attribution.family_id == BINDING["family_id"]
        for c in report.calls
    )
    assert report.total == sum(c.total for c in report.calls) > 0
    assert {c.attribution.task_revision for c in report.calls} == {
        "rev-1", "rev-2",
    }
    assert not ledger.usage_report(family_id="andere-familie").calls


def test_without_usage_task_stays_visibly_unattributed(
    monkeypatch, tmp_path
):
    connect_runner(monkeypatch)
    start_profile(tmp_path, write_profile(tmp_path))
    data = usage_store(tmp_path).load_record()["data"]
    assert "usage_task" not in data
    calls = CallLedger(usage_store(tmp_path)).usage_report().calls
    assert calls
    assert all(not c.attribution.complete for c in calls)


@pytest.mark.parametrize(
    "usage_task",
    [
        {**BINDING, "typo": "x"},
        {},
        *({k: v for k, v in BINDING.items() if k != missing}
          for missing in (
              "bead_id", "task_revision", "family_id", "family_revision"
          )),
        "text",
        {**BINDING, "bead_id": ""},
        {**BINDING, "task_revision": 1},
        {**BINDING, "task_revision": "rev\n1"},
        {**BINDING, "family_id": "x" * 513},
        {**BINDING, "family_revision": "   "},
    ],
)
def test_usage_task_validation_stays_strict(tmp_path, usage_task):
    path = write_profile(tmp_path, usage_task=usage_task)
    with pytest.raises(ProfileError, match="usage_task"):
        start_profile(tmp_path, path)
    assert not usage_store(tmp_path).run_dir.exists()


@pytest.mark.parametrize("binding", [
    None, {**BINDING, "parent_bead_id": None},
])
def test_null_binding_values_are_rejected_in_memory(tmp_path, binding):
    # TOML kennt null nicht; denselben Vertrag direkt prüfen.
    raw = {
        "workdir": str(tmp_path), "access_profile": "write",
        "finalization": {
            "target_workdir": str(tmp_path),
            "target_ref": "main", "commit_message": "Abschluss",
        },
        "usage_task": binding,
    }
    with pytest.raises(ProfileError, match="usage_task"):
        _validate(raw, profile_schema())


def test_rejected_usage_task_leaves_no_run_behind(tmp_path):
    path = write_profile(
        tmp_path, usage_task={**BINDING, "bead_id": "a\nb"}
    )
    with pytest.raises(ProfileError, match="usage_task.bead_id"):
        start_profile(tmp_path, path)
    assert not usage_store(tmp_path).run_dir.exists()


def test_max_length_value_is_accepted(monkeypatch, tmp_path):
    connect_runner(monkeypatch)
    path = write_profile(
        tmp_path, usage_task={**BINDING, "family_id": "x" * 512}
    )
    start_profile(tmp_path, path)
    calls = CallLedger(usage_store(tmp_path)).usage_report().calls
    assert calls
    assert all(c.attribution.family_id == "x" * 512 for c in calls)


def test_unknown_top_level_field_is_rejected(tmp_path):
    path = write_profile(tmp_path, usage_tsk=BINDING)
    with pytest.raises(ProfileError, match="usage_tsk"):
        start_profile(tmp_path, path)
    assert not usage_store(tmp_path).run_dir.exists()


def test_parent_bead_id_is_optional(monkeypatch, tmp_path):
    connect_runner(monkeypatch)
    binding = {
        k: v for k, v in BINDING.items() if k != "parent_bead_id"
    }
    start_profile(tmp_path, write_profile(tmp_path, usage_task=binding))
    data = usage_store(tmp_path).load_record()["data"]
    assert data["usage_task"] == binding
    calls = CallLedger(usage_store(tmp_path)).usage_report().calls
    assert calls
    assert all(c.attribution.complete for c in calls)
    assert all(c.attribution.parent_bead_id is None for c in calls)
