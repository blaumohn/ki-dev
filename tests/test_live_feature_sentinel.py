"""Sentinel-Historie bleibt bei Worker-Commits ohne Änderung stabil."""

import os
import subprocess

import pytest

from tests.live.feature_support import sentinel_history


@pytest.fixture
def sentinel_repo(tmp_path):
    def git(*args):
        return subprocess.run(
            ["git", *args], cwd=tmp_path, check=True,
            capture_output=True, text=True,
        ).stdout.strip()

    git("init", "-q", "-b", "main")
    sentinel = tmp_path / "REVIEW-SENTINEL.txt"
    sentinel.write_text("UNVERÄNDERT\n")
    git("add", ".")
    git("commit", "-q", "-m", "Live-Test vorbereiten")
    return tmp_path, sentinel, git


def test_worker_commit_preserves_sentinel_history(sentinel_repo):
    root, sentinel, git = sentinel_repo
    setup = git("rev-parse", "HEAD")
    before = sentinel_history(root, os.environ)
    assert before == [setup]
    (root / "MOCK.md").write_text("Runde features:1\n")
    git("add", ".")
    git("commit", "-q", "-m", "Worker-Ergebnis")
    assert git("rev-parse", "HEAD") != setup
    assert sentinel_history(root, os.environ) == before
    assert sentinel.read_text() == "UNVERÄNDERT\n"


def test_history_detects_committed_change_even_after_restore(
    sentinel_repo,
):
    root, sentinel, git = sentinel_repo
    before = sentinel_history(root, os.environ)
    for content in ("GEÄNDERT\n", "UNVERÄNDERT\n"):
        sentinel.write_text(content)
        git("add", ".")
        git("commit", "-q", "-m", "Sentinel geändert")
    assert sentinel.read_text() == "UNVERÄNDERT\n"
    assert sentinel_history(root, os.environ) != before
    assert len(sentinel_history(root, os.environ)) == 3
