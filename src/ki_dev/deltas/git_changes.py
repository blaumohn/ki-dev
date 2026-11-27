"""Git-Referenzgrenzen und Git-Deltas ueber die Git-Historie.

``ki-dev`` baut keine eigene Git-Snapshot- oder Vergleichslogik: die
Basis- und Ergebnisreferenz sind Commit-Hashes, der Delta ist die
Ausgabe von ``git diff``. Der Schrittcheckpoint haengt genau einen
Commit an; die laufende Pruefgeschichte wird nie umgeschrieben
(Anlage B, Planerausgabe 35).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from .command import HOST_GIT, run_command
from .contract import (
    ChangeMedium,
    GitDelta,
    GitFileChange,
    RefBoundary,
    VcsRef,
)


def capture_git_ref(repo: Path) -> VcsRef:
    """Erfasse den aktuellen ``HEAD``-Commit reproduzierbar."""
    out = _git(repo, "rev-parse", "HEAD")
    return VcsRef(ChangeMedium.GIT, out.strip())


def capture_worktree_ref(repo: Path) -> dict[str, str]:
    """Fingerabdruck des Arbeitsbaums: ``HEAD`` und Baum-Hash.

    Der Baum umfasst verfolgte und unverfolgte, nicht ignorierte
    Dateien. Er entsteht in einem temporären Index mit temporärem
    Objektverzeichnis; echter Index und Objektbestand bleiben
    unberührt, die echten Objekte sind als Alternate lesbar.
    """
    head = capture_git_ref(repo).value
    objects = _git(
        repo, "rev-parse", "--path-format=absolute", "--git-path",
        "objects",
    ).strip()
    with tempfile.TemporaryDirectory(prefix="ki-dev-index-") as scratch:
        store = Path(scratch) / "objects"
        store.mkdir()
        env = {
            "GIT_INDEX_FILE": str(Path(scratch) / "index"),
            "GIT_OBJECT_DIRECTORY": str(store),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": objects,
        }
        _git(repo, "read-tree", "HEAD", env=env)
        _git(repo, "add", "-A", env=env)
        tree = _git(repo, "write-tree", env=env).strip()
    return {"head": head, "tree": tree}


def main_worktree(repo: Path) -> Path:
    """Hauptarbeitsbaum zu ``repo``, auch aus verknuepftem Worktree.

    Er ist der Elternordner des gemeinsamen Git-Verzeichnisses.
    """
    out = _git(
        repo, "rev-parse", "--path-format=absolute", "--git-common-dir"
    )
    return Path(out.strip()).parent


def checkpoint_git_step(repo: Path, *, message: str) -> VcsRef:
    """Haenge den Schrittstand als genau einen Commit an.

    Ohne Arbeitsbaumaenderung entsteht kein Commit; der zurueckgegebene
    ``HEAD`` ist dann unveraendert und der Schrittdelta bleibt leer.
    Warum ein Schritt ohne Aenderung endete, entscheidet die
    No-op-/Ergebnispruefung, nicht dieser Aufruf.
    """
    if not message.strip():
        raise ValueError("checkpoint-Nachricht darf nicht leer sein")
    _git(repo, "add", "-A")
    if _has_staged_changes(repo):
        _git(repo, "commit", "--message", message)
    return capture_git_ref(repo)


def build_git_delta(repo: Path, boundary: RefBoundary) -> GitDelta:
    """Bilde den Git-Delta zwischen Basis- und Ergebnisreferenz."""
    if boundary.medium is not ChangeMedium.GIT:
        raise ValueError("RefBoundary ist nicht git")
    span = f"{boundary.base.value}..{boundary.result.value}"
    files = _name_status(repo, span)
    patch = _git(repo, "diff", span)
    return GitDelta(boundary=boundary, files=files, patch=patch)


def build_worktree_git_delta(repo: Path, base: VcsRef) -> GitDelta:
    """Laufbasis gegen HEAD, Index und Arbeitsbaum, ohne Checkpoint.

    Neue, nicht ignorierte Dateien gehören ebenfalls zum Ergebnis.
    Ein anderer HEAD allein ist noch kein inhaltlicher Unterschied.
    """
    boundary = RefBoundary(base, capture_git_ref(repo))
    files = _name_status(repo, base.value)
    untracked = _git(
        repo, "ls-files", "--others", "--exclude-standard", "-z"
    )
    files += tuple(
        GitFileChange("?", path)
        for path in untracked.split("\0") if path
    )
    return GitDelta(
        boundary, files, _git(repo, "diff", base.value, "--")
    )


def _name_status(repo: Path, span: str) -> tuple[GitFileChange, ...]:
    raw = _git(repo, "diff", "--name-status", span)
    changes = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        status, _, rest = line.partition("\t")
        path = rest.replace("\t", " -> ")
        changes.append(GitFileChange(status=status.strip(), path=path))
    return tuple(changes)


def _has_staged_changes(repo: Path) -> bool:
    staged = _git(repo, "diff", "--cached", "--name-only")
    return bool(staged.strip())


def _git(
    repo: Path, *args: str, env: dict[str, str] | None = None
) -> str:
    argv = [*HOST_GIT, "-C", str(repo), *args]
    return run_command(argv, env=env).require_success()
