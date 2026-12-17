"""Basisordner nach XDG und der Standardort der Transkripte.

Transkript-Snapshots sind dauerhafte Nutzerdaten und liegen deshalb
unter ``XDG_DATA_HOME``, nicht unter ``XDG_STATE_HOME``: Claude Code
löscht Rohsitzungen nach 30 Tagen, danach lässt sich ein Snapshot nicht
wiederherstellen. Alle Repos teilen einen Ordner: Das Archiv nimmt
Sitzungen aller Projekte auf, Sitzungs-IDs sind global eindeutig, der
Projektordner steht im Snapshot-Kopf, und eine über Klone stabile
Repo-Kennung gibt es nicht.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path, PurePosixPath

DATA_DEFAULT = ".local/share"
TRANSCRIPTS_SUBDIR = "ki-dev/transcripts"
CONTAINER_TRANSCRIPTS = (
    PurePosixPath("/home/agent") / DATA_DEFAULT / TRANSCRIPTS_SUBDIR
)
"""Ort der Transkripte im Agenten-Container, schreibgeschützt
eingebunden (``compose.transcripts.yaml``)."""


def transcripts_dir() -> Path:
    return data_home() / TRANSCRIPTS_SUBDIR


def runs_root() -> Path:
    """Wurzel der Laufdaten aller Repos."""
    return state_home() / "ki-dev/runs"


def data_home() -> Path:
    return _base_dir("XDG_DATA_HOME", DATA_DEFAULT)


def state_home() -> Path:
    return _base_dir("XDG_STATE_HOME", ".local/state")


def _base_dir(variable: str, default: str) -> Path:
    # XDG: relative Werte gelten als nicht gesetzt.
    configured = os.environ.get(variable, "")
    if os.path.isabs(configured):
        return Path(configured)
    return Path.home() / default


def main(argv: list[str] | None = None) -> None:
    """Interne Schnittstelle für scripts/agent-container.

    Kein Nutzerbefehl; gibt transcripts_dir() aus.
    """
    argparse.ArgumentParser(
        prog="python -m ki_dev.xdg_paths",
        description="Gibt den Transkriptordner des Hosts aus.",
    ).parse_args(argv)
    print(transcripts_dir())


if __name__ == "__main__":
    main()
