from __future__ import annotations

import json

import pytest

from ki_dev.flow_ops.implement.cli import RunConfigError
from ki_dev.flow_ops.implement.config import check_run_config
from ki_dev.flow_ops.implement.machine import Limits
from ki_dev.flow_ops.implement.runtime import (
    RunResumeError,
    RunRuntime,
    StaticEvidenceCollector,
)
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from tests.test_runner_cli import (
    _task,
)
from tests.test_runner_runtime import (
    FakeReviewer,
    FakeWorker,
    _context,
)


def test_resume_override_replaces_role_only_for_this_call(
    monkeypatch, tmp_path
):
    """``resume --adapter worker=mock``: die Rolle läuft mit dem Ersatz,
    die Kante nennt ihn; das Manifest behält die Profilrolle."""
    from ki_dev.flow_ops.implement import cli as runner_cli

    monkeypatch.setattr(
        runner_cli,
        "RepositoryEvidenceCollector",
        lambda **_: StaticEvidenceCollector((_context(1),)),
    )
    monkeypatch.setattr(
        runner_cli, "_finalizer", lambda _: StaticFinalizer()
    )
    config = {
        "task": "Auftrag",
        "acceptance_criteria": ["Kriterium 1"],
        "sources": [],
        "workdir": str(tmp_path),
        "access_profile": "write",
"finalization": {
            "target_workdir": str(tmp_path),
            "target_ref": "refs/heads/main",
            "commit_message": "Abschluss",
            "data_mode": "file_proposal",
        },
        "worker": {"executor": "inbox"},
        "review": {"executor": "mock", "answers": ["PASS"]},
        "tests": [],
    }
    runs = tmp_path / "runs"
    halted = runner_cli.start_run(config, run_id="r-1", runs_dir=runs)
    assert halted.status == "awaiting_input"

    result = runner_cli.resume_run(
        "r-1",
        runs_dir=runs,
        answer=None,
        overrides=runner_cli.adapter_overrides(["worker=mock"]),
    )

    assert result.status == "passed"
    assert (tmp_path / "MOCK.md").read_text() == "Runde 1\n"
    store = RunStore(runs, "r-1")
    manifest = store.load_manifest()["configuration"]
    assert manifest["worker"] == {"executor": "inbox"}
    records = [
        json.loads(line)
        for line in (store.run_dir / "events.jsonl")
        .read_text()
        .splitlines()
    ]
    worker = [r for r in records if r["state"] == "worker_step"]
    assert [r["adapter"] for r in worker] == ["mock"]



@pytest.mark.parametrize(
    ("values", "message"),
    [
        (["claude"], "nur inbox, manual, mock"),
        (["planner=manual"], "Rolle worker, review"),
    ],
)
def test_adapter_overrides_are_checked(values, message):
    from ki_dev.flow_ops.implement import cli as runner_cli

    with pytest.raises(RunConfigError, match=message):
        runner_cli.adapter_overrides(values)



def test_unknown_mock_answer_is_rejected():
    with pytest.raises(
        RunConfigError, match=r"review\.answers\.0: enum"
    ):
        check_run_config(
            {
                "workdir": "/w",
                "access_profile": "write",
                "worker": {"executor": "mock"},
                "review": {"executor": "mock", "answers": ["OK"]},
                "finalization": {
                    "target_workdir": "/z",
                    "target_ref": "refs/heads/main",
                    "commit_message": "c",
                    "data_mode": "file_proposal",
                },
            },
            "Profil",
        )



def test_existing_run_names_status_resume_and_new_id(tmp_path):
    def runtime():
        return RunRuntime(
            RunStore(tmp_path, "run-1"),
            FakeWorker(),
            FakeReviewer(["decision"]),
            StaticEvidenceCollector((_context(1),)),
            StaticFinalizer(),
        )

    with runtime() as run:
        run.start(_task("run-1"), Limits())
    with runtime() as run, pytest.raises(RunResumeError) as raised:
        run.start(_task("run-1"), Limits())
    message = str(raised.value)
    assert f"status run-1 --runs-dir {tmp_path}" in message
    assert f"resume run-1 --runs-dir {tmp_path}" in message
    assert "anderes --run-id" in message



