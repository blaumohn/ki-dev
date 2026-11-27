"""Fingerabdruck des Arbeitsbaums mit echtem git."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import pytest

from ki_dev.deltas import DeltaCommandError, capture_worktree_ref
from tests.deltas.conftest import _git


def _cached(repo: Path) -> str:
    return _run(repo, "diff", "--cached")


def _run(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    ).stdout


def test_unchanged_tree_gives_same_value(git_repo: Path):
    first = capture_worktree_ref(git_repo)
    assert set(first) == {"head", "tree"}
    assert capture_worktree_ref(git_repo) == first


def test_tracked_change_changes_value(git_repo: Path):
    before = capture_worktree_ref(git_repo)
    (git_repo / "README.md").write_text("# neu\n", encoding="utf-8")
    after = capture_worktree_ref(git_repo)
    assert after["tree"] != before["tree"]
    assert after["head"] == before["head"]


def test_untracked_file_changes_value(git_repo: Path):
    before = capture_worktree_ref(git_repo)
    (git_repo / "neu.py").write_text("print(1)\n", encoding="utf-8")
    assert capture_worktree_ref(git_repo) != before


def test_new_commit_changes_value(git_repo: Path):
    before = capture_worktree_ref(git_repo)
    _git(git_repo, "commit", "-q", "--allow-empty", "-m", "leer")
    after = capture_worktree_ref(git_repo)
    assert after["head"] != before["head"]
    assert after["tree"] == before["tree"]


def test_ignored_file_keeps_value(git_repo: Path):
    (git_repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
    _git(git_repo, "add", ".gitignore")
    _git(git_repo, "commit", "-q", "-m", "ignorieren")
    before = capture_worktree_ref(git_repo)
    (git_repo / "lauf.log").write_text("x\n", encoding="utf-8")
    assert capture_worktree_ref(git_repo) == before


def test_real_index_untouched_and_no_temp_file(
    git_repo: Path, tmp_path: Path, monkeypatch
):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    (git_repo / "README.md").write_text("# bereit\n", encoding="utf-8")
    _git(git_repo, "add", "README.md")
    (git_repo / "neu.py").write_text("print(1)\n", encoding="utf-8")
    staged = _cached(git_repo)
    assert staged
    objects = sorted((git_repo / ".git" / "objects").rglob("*"))
    capture_worktree_ref(git_repo)
    assert _cached(git_repo) == staged
    assert sorted((git_repo / ".git" / "objects").rglob("*")) == objects
    assert "?? neu.py" in _run(git_repo, "status", "--porcelain")
    assert list(scratch.iterdir()) == []


def test_no_git_repo_is_visible_error(tmp_path: Path):
    plain = tmp_path / "kein-repo"
    plain.mkdir()
    with pytest.raises(DeltaCommandError):
        capture_worktree_ref(plain)
