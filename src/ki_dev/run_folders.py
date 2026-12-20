"""Laufordner aller Repos unter einer Laufwurzel.

Die Wurzel enthält je Repo einen Ordner und darin je Lauf einen Ordner
mit Datensatz. ``FINISHED`` ist der Status beendeter Läufe; Aufräumen
der Images und Bereinigung der Runtime-Versionen lesen ihn.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from ki_dev.run_store import RunStore

FINISHED = "finished"


def run_stores(root: Path) -> Iterator[tuple[str, RunStore]]:
    """Repo-Ordner und Ablage je Eintrag, nach Namen sortiert."""
    for repo in sorted(root.iterdir()):
        if not repo.is_dir():
            continue
        for store in folder_stores(repo):
            yield repo.name, store


def folder_stores(folder: Path) -> Iterator[RunStore]:
    """Ablage je Eintrag eines Laufordners (RUN direkt), sortiert."""
    # Sperrdateien neben den Laufordnern haben keinen Datensatz
    # und fallen beim Lesen heraus.
    for entry in sorted(folder.iterdir()):
        yield RunStore(folder, entry.name)
