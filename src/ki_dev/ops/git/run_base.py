"""Git-Laufbasis eines Laufs mit Finalisierung beim Start bestimmen.

Nach einem Halt hinter dem Review-Checkpoint steht HEAD auf
Review-Arbeitsstand-Commits über der Zielreferenz. Die Laufbasis ist
dann deren Vorfahre auf der Zielreferenz; Git bleibt unverändert.
"""

from __future__ import annotations

from pathlib import Path

from ki_dev.ops.git.support import (
    REVIEW_CHECKPOINT_MESSAGE,
    FinalizationFailure,
    _is_ancestor,
    _run_git,
)


def finalization_base(source: Path, target_ref: str, head: str) -> str:
    """Laufbasis zum beim Start erfassten ``head``.

    ``head`` auf ``target_ref``: ``head``. Nur Review-Arbeitsstand-
    Commits darüber: deren Vorfahre auf ``target_ref``. Jeder andere
    Commit ist ein Fehler; nichts wird zurückgenommen."""
    target = _target_commit(source, target_ref)
    if _is_ancestor(source, head, target):
        return head
    foreign = [
        commit
        for commit, parents in _commits_over(source, target, head)
        if not _is_checkpoint(source, commit, parents)
    ]
    if foreign:
        raise FinalizationFailure(_foreign_message(
            source, target_ref, foreign
        ))
    return _git_out(source, "merge-base", head, target)


def _target_commit(source: Path, target_ref: str) -> str:
    code, out, _ = _run_git(
        source,
        ("rev-parse", "--verify", "-q", f"{target_ref}^{{commit}}"),
    )
    if code == 1:
        raise FinalizationFailure(
            f"Zielreferenz {target_ref} nicht auflösbar"
        )
    return out.strip()


def _commits_over(
    source: Path, target: str, head: str
) -> list[tuple[str, list[str]]]:
    """Commits in ``target..head`` mit ihren Eltern."""
    lines = _git_out(
        source, "rev-list", "--parents", f"{target}..{head}"
    ).splitlines()
    return [
        (fields[0], fields[1:])
        for fields in (line.split() for line in lines) if fields
    ]


def _is_checkpoint(
    source: Path, commit: str, parents: list[str]
) -> bool:
    return len(parents) == 1 and _git_out(
        source, "show", "-s", "--format=%B", commit
    ) == REVIEW_CHECKPOINT_MESSAGE


def _foreign_message(
    source: Path, target_ref: str, foreign: list[str]
) -> str:
    listed = "; ".join(
        f"{_git_out(source, 'rev-parse', '--short', commit)} "
        f"{_git_out(source, 'show', '-s', '--format=%s', commit)}"
        for commit in foreign
    )
    return (
        f"Arbeitszweig enthält über {target_ref} Commits, die kein "
        f"Review-Arbeitsstand sind: {listed}. Nichts wurde "
        "zurückgenommen."
    )


def _git_out(source: Path, *args: str) -> str:
    """Ausgabe ohne Endleerzeichen; Exit 1 ist hier ein Fehler."""
    code, out, _ = _run_git(source, args)
    if code != 0:
        raise FinalizationFailure(f"git {args[0]}: Exit {code}")
    return out.rstrip()
