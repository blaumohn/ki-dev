"""Standardort der Laufdaten: ``XDG_STATE_HOME/ki-dev/runs/<repo>``.

Nur ki-dev liest und schreibt Laufdaten, Agenten bekommen ihren Auftrag
von ki-dev; ins Repo gehören sie nicht. Je Repo ein Ordner, weil feste
Lauf-IDs (``--run-id version-fix``) sonst zwischen Repos kollidieren.
Alle Worktrees eines Repos teilen ihn: ``resume`` findet den Lauf aus
Hauptcheckout und Arbeits-Worktree.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from ki_dev.deltas import HOST_GIT, run_command
from ki_dev.xdg_paths import state_home


def default_runs_dir(cwd: Path | None = None) -> Path:
    project = _project_root((cwd or Path.cwd()).resolve())
    digest = hashlib.sha256(str(project).encode()).hexdigest()[:8]
    return runs_root() / f"{project.name}-{digest}"


def runs_root() -> Path:
    """Wurzel der Laufdaten aller Repos."""
    return state_home() / "ki-dev/runs"


def _project_root(cwd: Path) -> Path:
    """Wurzel des Hauptcheckouts; ohne Git der Ordner selbst."""
    output = run_command(
        [
            *HOST_GIT,
            "-C",
            str(cwd),
            "rev-parse",
            "--path-format=absolute",
            "--git-common-dir",
        ]
    )
    if output.exit_code != 0:
        return cwd
    return Path(output.stdout.strip()).parent
