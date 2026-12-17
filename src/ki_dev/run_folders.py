"""Laufordner aller Repos unter einer Laufwurzel.

Die Wurzel enthält je Repo einen Ordner und darin je Lauf einen Ordner
mit Datensatz.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from ki_dev.run_store import RunStore


def run_stores(root: Path) -> Iterator[tuple[str, RunStore]]:
    """Repo-Ordner und Ablage je Eintrag, nach Namen sortiert."""
    for repo in sorted(root.iterdir()):
        if not repo.is_dir():
            continue
        # Sperrdateien neben den Laufordnern haben keinen Datensatz
        # und fallen beim Lesen heraus.
        for entry in sorted(repo.iterdir()):
            yield repo.name, RunStore(repo, entry.name)
