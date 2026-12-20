"""Liste der Laufordner, die ``start`` mit ``--runs-dir`` bekam.

Neutral: importiert aus ki_dev nur ``runtime_version``. Nutzer ist die
Bereinigung alter Runtime-Versionen (bd:mloz.3.2); sie muss auch Läufe
außerhalb von ``runs_root()`` kennen.

Ablage: ``DATA/runs-dirs`` (DATA wie ``data_dir``), UTF-8, je Zeile ein
absoluter Pfad, von Hand ergänzbar. Leerzeilen und Doppel stören
nicht. Eine leere Datei heißt: keine weiteren Laufordner. Eine
fehlende Datei heißt: Die Liste ist noch nicht eingerichtet; die
Bereinigung setzt dann aus und verlangt den Handschritt.
"""

from __future__ import annotations

import fcntl
import os
from collections.abc import Mapping
from pathlib import Path

from ki_dev.runtime_version import RuntimeVersionError, data_dir

RUNS_DIRS = "runs-dirs"


class RunsDirsError(ValueError):
    """Liste nicht lesbar, nicht schreibbar oder ungültig."""


def parse_runs_dirs(raw: bytes, name: str) -> list[Path]:
    """Pfade aus dem Inhalt ``raw`` der Liste ``name``, ohne Doppel.

    Reihenfolge des ersten Auftretens. Meldungen nennen Liste und
    Zeile, nie den Rohwert.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise RunsDirsError(
            f"{name}: ungültige Kodierung (UTF-8 erwartet)"
        ) from None
    paths: list[Path] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        path = Path(line)
        if not path.is_absolute():
            raise RunsDirsError(f"{name}:{number}: kein absoluter Pfad")
        if path not in paths:
            paths.append(path)
    return paths


def read_runs_dirs(data: Path) -> list[Path] | None:
    """Laufordner aus ``data/runs-dirs``; ``None``: Liste fehlt."""
    path = data / RUNS_DIRS
    try:
        with path.open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_SH)
            raw = handle.read()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise RunsDirsError(f"{path}: nicht lesbar") from exc
    return parse_runs_dirs(raw, str(path))


def register(environ: Mapping[str, str], runs_dir: Path) -> Path:
    """``runs_dir`` aufgelöst eintragen; liefert den Pfad der Liste.

    Die exklusive Sperre macht gleichzeitige Einträge desselben
    Ordners zu einer Zeile. Eine ungültige Liste bleibt ein Fehler.
    """
    try:
        data = data_dir(environ)
    except RuntimeVersionError as exc:
        raise RunsDirsError(str(exc)) from exc
    path = data / RUNS_DIRS
    try:
        data.mkdir(parents=True, exist_ok=True)
        with path.open("a+b") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            handle.seek(0)
            raw = handle.read()
            entry = runs_dir.resolve()
            if entry not in parse_runs_dirs(raw, str(path)):
                handle.write(_line(raw, entry))
                handle.flush()
                os.fsync(handle.fileno())
    except OSError as exc:
        raise RunsDirsError(f"{path}: nicht schreibbar") from exc
    return path


def _line(raw: bytes, entry: Path) -> bytes:
    """Zeile für ``entry``; fehlt der Umbruch am Ende, erst ``\\n``."""
    prefix = b"\n" if raw and not raw.endswith(b"\n") else b""
    return prefix + f"{entry}\n".encode()
