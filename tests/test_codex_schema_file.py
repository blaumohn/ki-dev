"""Ort der Codex-Schema-Datei je Prozessstart (ki-dev-ablauf-h0st).

Im Container sieht Codex das System-Temp des Hosts nicht; die Datei
liegt dann im Git-Verzeichnis des Worktrees, das der Launcher unter
demselben Pfad einbindet.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import pytest

from ki_dev.adapter.executors import CodexCliAdapter, ContainerProcess
from ki_dev.adapter.executors.container import CALL_FILES
from ki_dev.adapter.executors.contract import (
    Effort,
    TurnRequest,
    TurnResult,
    TurnStatus,
)
from tests.test_container_process import LAUNCHER, _repo

SCHEMA = {"type": "object"}


def _worktree(tmp_path: Path) -> tuple[Path, Path]:
    repo = _repo(tmp_path / "repo")
    work = tmp_path / "bau"
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-q", str(work)],
        check=True,
    )
    git_dir = repo / ".git/worktrees/bau"
    return work, git_dir


class _Recorder:
    """Merkt sich die Schema-Datei des Aufrufs und ihren Inhalt."""

    def __init__(self, parent: Path | None = None) -> None:
        self.parent = parent
        self.schema: Path | None = None
        self.content = ""

    def __call__(self, argv, **_kwargs) -> TurnResult:
        self.schema = Path(argv[argv.index("--output-schema") + 1])
        self.content = self.schema.read_text(encoding="utf-8")
        return TurnResult(
            status=TurnStatus.OK,
            exit_code=0,
            stdout="",
            stderr="",
            argv=tuple(argv),
            duration_s=0.0,
        )


class _ContainerRecorder(_Recorder):
    def call_file_parent(self, _cwd: Path | None) -> Path:
        assert self.parent is not None
        return self.parent


def _send(runner, workdir: Path) -> None:
    adapter = CodexCliAdapter(runner=runner)
    adapter.send_turn(
        TurnRequest(
            session_id="s",
            message="m",
            model="gpt",
            effort=Effort.HIGH,
            workdir=workdir,
            output_schema=SCHEMA,
        )
    )


def test_container_reads_schema_from_worktree_git_dir(tmp_path):
    work, git_dir = _worktree(tmp_path)
    parent = ContainerProcess(LAUNCHER, "agent:test").call_file_parent(
        work
    )
    assert parent == git_dir.resolve() / CALL_FILES

    runner = _ContainerRecorder(parent)
    _send(runner, work)

    assert runner.schema is not None
    assert runner.schema.parent.parent == parent
    assert runner.content == '{"type": "object"}'
    # Nach dem Aufruf entfernt, und nie im Worktree sichtbar.
    assert not runner.schema.exists()
    status = subprocess.run(
        ["git", "-C", str(work), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert status == ""


def test_local_process_keeps_system_temp(tmp_path):
    runner = _Recorder()
    _send(runner, tmp_path)
    assert runner.schema is not None
    assert runner.schema.is_relative_to(Path(tempfile.gettempdir()))
    assert not runner.schema.exists()


def test_container_without_git_worktree_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="kein Git-Worktree"):
        ContainerProcess(LAUNCHER, "agent:test").call_file_parent(
            tmp_path
        )
