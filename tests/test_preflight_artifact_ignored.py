import subprocess
from pathlib import Path

import pytest

from ki_dev.ops.checks.preflight import (
    ARTIFACT_DIR,
    PreflightConfig,
    run_preflight,
)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    ).stdout


@pytest.mark.parametrize("existing_directory", [False, True])
def test_artifact_is_ignored_in_foreign_repo(
    tmp_path: Path, existing_directory: bool
):
    git(tmp_path, "init", "-q")
    directory = tmp_path / ARTIFACT_DIR
    if existing_directory:
        directory.mkdir(parents=True)

    report = run_preflight(
        PreflightConfig(corrections=(), checks=()), tmp_path,
        parallel=1,
    )

    assert (tmp_path / report.artifact).is_file()
    assert (directory / ".gitignore").read_text() == "*\n"
    assert git(tmp_path, "status", "--porcelain") == ""
    git(tmp_path, "add", "-A")
    assert git(tmp_path, "diff", "--cached", "--name-only") == ""


def test_existing_ignore_is_preserved(tmp_path: Path):
    directory = tmp_path / ARTIFACT_DIR
    directory.mkdir(parents=True)
    ignore = directory / ".gitignore"
    ignore.write_text("*.json\n")

    run_preflight(
        PreflightConfig(corrections=(), checks=()), tmp_path,
        parallel=1,
    )

    assert ignore.read_text() == "*.json\n"
