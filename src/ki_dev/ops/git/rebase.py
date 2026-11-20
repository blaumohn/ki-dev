"""Geprüften Arbeitsstand auf eine seit Laufbeginn bewegte
Zielreferenz setzen, ohne Konflikte aufzulösen."""

from __future__ import annotations

import os
from pathlib import Path

from plumbum import ProcessExecutionError, ProcessTimedOut, local

from ki_dev.deltas import HOST_GIT
from ki_dev.ops.git.support import (
    FinalizationFailure,
    _git,
    _require_clean,
    _text,
)

_GIT_TIMEOUT_S = 60

REBASED = "rebased"
REBASED_OVERLAP = "rebased_overlap"
REBASE_CONFLICT = "rebase_conflict"


def rebase_reviewed(
    frozen: dict[str, object], run_base: dict[str, object]
) -> dict[str, object]:
    """Konfliktfreien Stand auf das neue Ziel setzen; ``run_base``
    erhält das neue Ziel als Git-Basis. Disjunkte Dateien:
    ``rebased``, gemeinsame Dateien: ``rebased_overlap``, Konflikt
    oder nicht nachfolgendes Ziel: ``rebase_conflict`` ohne Wirkung."""
    source = Path(_text(frozen, "source_workdir"))
    target = Path(_text(frozen, "target_workdir"))
    _require_clean(source, "gepruefter Arbeitsstand")
    _require_clean(target, "Zielarbeitsstand")
    actual_ref = _git(target, "symbolic-ref", "-q", "HEAD")
    if actual_ref != _text(frozen, "target_ref"):
        raise FinalizationFailure(
            "Ziel-Worktree steht auf fremder Referenz: "
            f"{actual_ref} != {_text(frozen, 'target_ref')}"
        )
    base = _git_base(run_base)
    head = _git(source, "rev-parse", "HEAD")
    _require_reviewed_head(source, head, frozen, base)
    new_target = _git(target, "rev-parse", "HEAD")
    if not _is_ancestor(source, base, new_target):
        return _conflict(
            run_base,
            f"Zielreferenz {new_target} folgt nicht auf die "
            f"Laufbasis {base}",
        )
    own = _changed(source, base, head)
    foreign = _changed(source, base, new_target)
    overlap = sorted(own & foreign)
    if new_target != base:
        tree = _merged_tree(source, new_target, head)
        if tree is None:
            return _conflict(
                run_base,
                "Konflikt mit der neuen Zielreferenz in: "
                + ", ".join(overlap),
            )
        commit = _commit(source, frozen, tree, new_target)
        _git(source, "reset", "--keep", commit)
    return {
        "event": REBASED_OVERLAP if overlap else REBASED,
        "run_base": _with_git(run_base, new_target),
        "detail": (
            "gemeinsame Dateien: " + ", ".join(overlap)
            if overlap else f"auf {new_target} neu aufgesetzt"
        ),
    }


def _conflict(run_base: dict[str, object], detail: str) -> dict:
    return {
        "event": REBASE_CONFLICT, "run_base": run_base,
        "detail": detail,
    }


def _merged_tree(repo: Path, ours: str, theirs: str) -> str | None:
    """Baum der Zusammenführung; ``None`` bei Konflikt (Exit 1)."""
    code, out, _ = _run_git(
        repo, ("merge-tree", "--write-tree", ours, theirs),
    )
    if code == 1:
        return None
    return out.splitlines()[0].strip()


def _run_git(
    repo: Path, args: tuple[str, ...]
) -> tuple[int, str, str]:
    """Git mit erwarteten Exitcodes 0 und 1; alles andere ist ein
    sichtbarer Fehler."""
    git = local[HOST_GIT[0]][list(HOST_GIT[1:])]
    try:
        return git["-C", str(repo), *args].run(
            retcode=(0, 1), timeout=_GIT_TIMEOUT_S,
        )
    except ProcessTimedOut as exc:
        raise FinalizationFailure(
            f"git {args[0]}: Zeitgrenze {_GIT_TIMEOUT_S} s"
        ) from exc
    except ProcessExecutionError as exc:
        raise FinalizationFailure(
            f"git {args[0]}: Exit {exc.retcode}"
        ) from exc
    except OSError as exc:
        raise FinalizationFailure(
            f"git {args[0]} nicht startbar: {exc.strerror}"
        ) from exc


def _commit(
    repo: Path, frozen: dict[str, object], tree: str, parent: str
) -> str:
    name = _text(frozen, "author_name")
    email = _text(frozen, "author_email")
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email,
    }
    return _git(
        repo, "commit-tree", tree, "-p", parent,
        "-m", "ki-dev: Arbeitsstand auf neue Zielreferenz gesetzt",
        env=env,
    )


def _changed(repo: Path, start: str, end: str) -> set[str]:
    names = _git(repo, "diff", "--name-only", start, end)
    return {line for line in names.splitlines() if line}


def _require_reviewed_head(
    repo: Path, head: str, frozen: dict[str, object], base: str
) -> None:
    """Nur der geprüfte Commit oder ein früheres Neuaufsetzen genau
    dieses Commits (Eltern: Laufbasis, Baum: Zusammenführung) darf neu
    aufgesetzt werden."""
    reviewed = _text(frozen, "reviewed_commit")
    if head == reviewed:
        return
    parents = _git(repo, "rev-list", "--parents", "-n", "1", head)
    if parents.split()[1:] == [base] and _git(
        repo, "rev-parse", f"{head}^{{tree}}"
    ) == _merged_tree(repo, base, reviewed):
        return
    raise FinalizationFailure(
        "gepruefter Arbeitszweig ist nach PASS gedriftet: "
        f"{head} != {_text(frozen, 'reviewed_commit')}"
    )


def _is_ancestor(repo: Path, older: str, newer: str) -> bool:
    """Exit 1 ist der Befund „kein Vorfahre“; jeder andere Fehler
    bleibt ein Fehler der Finalisierung."""
    code, _, _ = _run_git(
        repo, ("merge-base", "--is-ancestor", older, newer),
    )
    return code == 0


def _git_base(run_base: dict[str, object]) -> str:
    item = run_base.get("git")
    value = item.get("value") if isinstance(item, dict) else None
    if not isinstance(value, str) or not value:
        raise FinalizationFailure("run_base ohne Git-Referenz")
    return value


def _with_git(run_base: dict[str, object], value: str) -> dict:
    item = run_base["git"]
    assert isinstance(item, dict)
    return {**run_base, "git": {**item, "value": value}}
