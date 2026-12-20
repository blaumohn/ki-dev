"""Übergabe von ``resume`` an die Runtime-Version des Laufs.

Ein Lauf setzt in der Version fort, mit der er startete (Feld
``runtime`` in ``manifest.json``). Die Übergabe geschieht vor dem Laden
des Ablaufs, sonst lüde der Prozess Ablauf und Ops der aufrufenden
Version.

Der Prozess wird per ``os.execv`` ersetzt, nicht über Plumbum gestartet:
Es entsteht kein Kindprozess, für den Frist und Exitcode festzulegen
wären; Konsole, Signale und Exitstatus gehören danach dem Lauf in seiner
Version. Ausnahme zur Technikleitlinie siehe dort (Abschnitt Ausnahmen).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from ki_dev.deltas import DeltaCommandError
from ki_dev.run_paths import default_runs_dir
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runtime_version import (
    VERSIONS,
    Runtime,
    RuntimeVersionError,
    data_dir,
    process_runtime,
    read_runtime,
    recorded_runtime,
)

# Optionen von ``resume`` ohne Wert; ein Test bindet die Menge an den
# echten Befehl.
RESUME_FLAGS = frozenset({"--abandon-interrupted"})
RUNS_DIR = "--runs-dir"
HELP = "--help"
ENTRY = "venv/bin/ki-dev"
# Erwartete Fehler beim Lesen von Manifest, Laufordner und Marker; ihre
# Meldungen nennen Pfad oder Feld und gehen unverändert an den Menschen.
READ_ERRORS = (RunStoreError, ValueError, DeltaCommandError, OSError)


class RuntimeHandoverError(Exception):
    """Übergabe unmöglich; die Meldung ist fertig für den Menschen."""


def resume_reference(
    rest: Sequence[str],
) -> tuple[str, Path | None] | None:
    """RUN und ``--runs-dir`` aus den Argumenten nach NAME.

    ``None``, wenn kein ``resume`` mit RUN vorliegt oder Hilfe verlangt
    ist; Hilfe und Aufruffehler meldet dann der normale Pfad.
    """
    if not rest or rest[0] != "resume":
        return None
    run: str | None = None
    runs_dir: Path | None = None
    words = iter(rest[1:])
    for word in words:
        if word == "--":
            run = run if run is not None else next(words, None)
            break
        if not word.startswith("-") or word == "-":
            run = word if run is None else run
            continue
        if not word.startswith("--"):
            return None
        name, has_value, value = word.partition("=")
        if name == HELP:
            return None
        if not has_value and name not in RESUME_FLAGS:
            value = next(words, None)
        if name == RUNS_DIR and value is not None:
            runs_dir = Path(value)
    if run is None:
        return None
    return run, runs_dir


def hand_over(
    name_args: Sequence[str],
    reference: tuple[str, Path | None],
    environ: Mapping[str, str],
    prefix: str,
) -> None:
    """Prozess durch ``ki-dev`` der Version des Laufs ersetzen.

    Kehrt zurück, wenn der Lauf ohne Version startete oder schon in
    seiner Version läuft. ``name_args`` sind die Argumente von
    ``run_flow`` (``[NAME, "resume", …]``).
    """
    try:
        target = run_target(name_args, reference, environ, prefix)
    except RuntimeVersionError as error:
        message = f"runtime_version: {error}"
        raise RuntimeHandoverError(message) from None
    except READ_ERRORS as error:
        raise RuntimeHandoverError(str(error)) from None
    if target is not None:
        replace_process(target, name_args)


def run_target(
    name_args: Sequence[str],
    reference: tuple[str, Path | None],
    environ: Mapping[str, str],
    prefix: str,
) -> Runtime | None:
    """Version, an die übergeben wird; ``None``: hier fortsetzen.

    Die eigene Version wird erst nach der des Laufs gelesen, damit ein
    ungültiger eigener Marker Läufe ohne Version nicht stört.
    """
    run, runs_dir = reference
    store = RunStore((runs_dir or default_runs_dir()).resolve(), run)
    version_id = recorded_runtime(store.load_manifest())
    if version_id is None:
        return None
    own = process_runtime(prefix)
    if own is not None and own.id == version_id:
        return None
    data = data_dir(environ)
    target = read_runtime(data / VERSIONS / version_id / "venv")
    if target is None:
        raise RuntimeHandoverError(
            f"Lauf {run} wurde mit Runtime-Version {version_id}"
            f" gestartet; sie fehlt unter {data / VERSIONS}/."
            f" Ausweg: neuen Lauf starten"
            f" (ki-dev -f {name_args[0]} start BEAD)."
        )
    return target


def replace_process(target: Runtime, name_args: Sequence[str]) -> None:
    """Ausgaben leeren und ``ki-dev`` der Version mit ``-f`` starten."""
    entry = str(target.root / ENTRY)
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        os.execv(entry, [entry, "-f", *name_args])
    except OSError as error:
        raise RuntimeHandoverError(
            f"Runtime-Version {target.id} lässt sich nicht starten:"
            f" {error.strerror}"
        ) from None
