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

import os
from pathlib import Path

DATA_DEFAULT = ".local/share"
TRANSCRIPTS_SUBDIR = "ki-dev/transcripts"


def transcripts_dir() -> Path:
    return data_home() / TRANSCRIPTS_SUBDIR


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
