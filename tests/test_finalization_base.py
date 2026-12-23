"""Git-Laufbasis über Review-Arbeitsstand-Commits, echtes Git."""

import subprocess
from pathlib import Path

import pytest

from ki_dev.ops.git.run_base import finalization_base
from ki_dev.ops.git.support import (
    REVIEW_CHECKPOINT_MESSAGE,
    FinalizationFailure,
)

SRC = Path(__file__).resolve().parents[1] / "src"
MAIN = "refs/heads/main"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _commit(repo: Path, name: str, message: str) -> str:
    (repo / name).write_text(f"{name}\n")
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    """Zielzweig main mit einem Commit; Arbeitszweig work im
    Worktree."""
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _commit(main, "basis.txt", "Basis")
    work = tmp_path / "work"
    _git(main, "worktree", "add", "-q", "-b", "work", str(work))
    return main, work


def _head(work: Path) -> str:
    return _git(work, "rev-parse", "HEAD")


def test_one_checkpoint_returns_its_parent(repo):
    _, work = repo
    base = _head(work)
    _commit(work, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    assert finalization_base(work, MAIN, _head(work)) == base


def test_stacked_checkpoints_return_ancestor_on_target(repo):
    main, work = repo
    base = _head(work)
    _commit(work, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    _commit(work, "b.txt", REVIEW_CHECKPOINT_MESSAGE)
    _commit(main, "fremd.txt", "Ziel rückt weiter")
    assert finalization_base(work, MAIN, _head(work)) == base


def test_head_equal_to_target_stays_head(repo):
    _, work = repo
    head = _head(work)
    assert finalization_base(work, MAIN, head) == head


def test_head_behind_advanced_target_stays_head(repo):
    main, work = repo
    head = _head(work)
    _commit(main, "neu.txt", "Ziel rückt weiter")
    assert finalization_base(work, MAIN, head) == head


def test_checkpoint_message_with_trailing_newline_counts(repo):
    _, work = repo
    base = _head(work)
    _commit(work, "a.txt", REVIEW_CHECKPOINT_MESSAGE + "\n\n")
    assert finalization_base(work, MAIN, _head(work)) == base


@pytest.mark.parametrize("between", [False, True])
def test_foreign_commit_is_reported_and_kept(repo, between):
    _, work = repo
    if between:
        _commit(work, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    foreign = _commit(work, "f.txt", "Eigener Commit\n\nText")
    if between:
        _commit(work, "b.txt", REVIEW_CHECKPOINT_MESSAGE)
    head = _head(work)
    with pytest.raises(FinalizationFailure) as caught:
        finalization_base(work, MAIN, head)
    message = str(caught.value)
    assert _git(work, "rev-parse", "--short", foreign) in message
    assert "Eigener Commit" in message
    assert "Text" not in message
    assert "zurückgenommen" in message
    assert _head(work) == head


def test_similar_message_is_foreign(repo):
    _, work = repo
    _commit(work, "a.txt", REVIEW_CHECKPOINT_MESSAGE + " 2")
    with pytest.raises(FinalizationFailure, match="kein Review"):
        finalization_base(work, MAIN, _head(work))


def test_merge_with_checkpoint_message_is_foreign(repo):
    _, work = repo
    side = work.parent / "seite"
    _git(work, "worktree", "add", "-q", "-b", "seite", str(side))
    _commit(side, "s.txt", REVIEW_CHECKPOINT_MESSAGE)
    _commit(work, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    _git(work, "merge", "-q", "--no-ff", "-m",
         REVIEW_CHECKPOINT_MESSAGE, "seite")
    head = _head(work)
    with pytest.raises(FinalizationFailure) as caught:
        finalization_base(work, MAIN, head)
    message = str(caught.value)
    assert _git(work, "rev-parse", "--short", head) in message
    assert message.count(";") == 0


def test_unresolvable_target_names_ref_without_git_output(repo):
    _, work = repo
    _commit(work, "a.txt", REVIEW_CHECKPOINT_MESSAGE)
    with pytest.raises(FinalizationFailure) as caught:
        finalization_base(work, "refs/heads/fehlt", _head(work))
    assert str(caught.value) == (
        "Zielreferenz refs/heads/fehlt nicht auflösbar"
    )


def test_checkpoint_message_has_one_literal():
    literal = f'"{REVIEW_CHECKPOINT_MESSAGE}"'
    hits = [
        path.relative_to(SRC).as_posix()
        for path in SRC.rglob("*.py")
        if REVIEW_CHECKPOINT_MESSAGE in path.read_text(encoding="utf-8")
    ]
    assert hits == ["ki_dev/ops/git/support.py"]
    assert literal in (SRC / hits[0]).read_text(encoding="utf-8")
