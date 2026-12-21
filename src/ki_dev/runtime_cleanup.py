"""Alte Runtime-Versionen unter ``DATA/versions`` bereinigen.

Neutral: importiert aus ki_dev nur ``runtime_version``,
``run_store``, ``run_folders``, ``runs_dirs`` und ``xdg_paths``.
``scripts/setup-runtime.sh`` ruft das Modul nach dem Bau und vor
``activate`` mit dem Python der neuen Version auf; ``current`` zeigt
dabei noch auf die vorige Version.

Behaltregel: Erhalten bleiben die aktive Version, die eigene (gerade
gebaute), jede Version, deren Pfad ``/versions/ID/`` in einer
Befehlszeile laufender Prozesse steht, und jede Version, die ein Lauf
in ``manifest.runtime`` nennt, solange er keinen Datensatz oder einen
Status außer ``finished`` hat. Läufe liegen unter ``runs_root()``
(``REPO/RUN``) und in den Laufordnern der Liste ``DATA/runs-dirs``
(``RUN`` direkt). Die ganze Bereinigung hält die Umschaltsperre
``DATA/versions.lock``; sie läuft nie gleichzeitig mit ``activate``.

Läufe ohne Runtime-Version können in der Liste fehlen (``start`` trägt
sie bei nicht schreibbarer Liste nicht ein); sie halten keine Version.

Aussetzfall: Fehlt ``DATA/runs-dirs``, löscht die Bereinigung nichts
und meldet, dass die vorhandenen Laufordner einzutragen sind. Jeder
Lesefehler (ps, Manifest, Datensatz, Marker, Liste) bricht vor dem
ersten Löschen ab.

Restrisiken:

(a) Wer während der Bereinigung von Hand einen Einstieg unter
    ``versions/ALT/`` startet, kann ALT verlieren.
(b) Übergang: Ein Rückfallbefehl älterer Bauten startet das
    ``activate`` seiner Version, das die Sperre nicht kennt.
(c) Startet eine Version vor bd:mloz.3.5 (etwa nach ``runtime-use``)
    einen Lauf mit ``--runs-dir``, steht dessen Ordner nur in der
    Liste, wenn ihn jemand von Hand einträgt.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path

from jsonschema import Draft202012Validator
from plumbum import CommandNotFound, local
from plumbum.commands.processes import (
    ProcessExecutionError,
    ProcessTimedOut,
)

from ki_dev.run_folders import FINISHED, folder_stores, run_stores
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runs_dirs import RunsDirsError, read_runs_dirs
from ki_dev.runtime_version import (
    CURRENT,
    ID_BODY,
    MARKER,
    VERSIONS,
    RuntimeVersionError,
    active_version,
    data_dir,
    field_parts,
    finished_folders,
    first_error,
    process_runtime,
    read_runtime,
    recorded_runtime,
    switch_lock,
)
from ki_dev.xdg_paths import runs_root

PS_TIMEOUT_S = 10
SUSPENDED = (
    "Bereinigung ausgesetzt: DATA/runs-dirs fehlt; vorhandene "
    "Laufordner eintragen (leere Datei: keine)"
)
RUNNING = re.compile(f"/{VERSIONS}/({ID_BODY})/")

# Datensatz, soweit die Bereinigung ihn liest.
RUN_STATUS = Draft202012Validator({
    "type": "object",
    "properties": {"status": {"type": "string"}},
    "required": ["status"],
})


class CleanupError(Exception):
    """Bereinigung abgebrochen, bevor etwas gelöscht wurde."""


def clean(
    data: Path,
    runs: Path,
    own: str | None,
    commands: Callable[[], Sequence[str]],
) -> list[str]:
    """Unbenutzte Versionen unter ``data`` löschen; liefert Meldezeilen.

    ``own`` ist die Kennung der gerade gebauten Version, ``commands``
    liefert die Befehlszeilen laufender Prozesse.
    """
    with switch_lock(data):
        candidates = cleanup_candidates(data, own)
        if not candidates:
            return []
        try:
            folders = read_runs_dirs(data)
        except RunsDirsError as exc:
            raise CleanupError(str(exc)) from exc
        if folders is None:
            return [SUSPENDED]
        lines = [
            f"Laufordner fehlt: {folder}"
            for folder in folders if not folder.is_dir()
        ]
        running = running_versions(commands())
        rest = [item for item in candidates if item not in running]
        held = held_versions(
            run_entries(runs, [f for f in folders if f.is_dir()]), rest
        )
        for version_id in candidates:
            if version_id in running:
                lines.append(f"Behalten: {version_id} (Prozess)")
            elif version_id in held:
                lines.append(
                    f"Behalten: {version_id} (Lauf {held[version_id]})"
                )
        for version_id in rest:
            if version_id not in held:
                remove_version(data / VERSIONS / version_id)
                lines.append(f"Bereinigt: {version_id}")
        return lines


def cleanup_candidates(data: Path, own: str | None) -> list[str]:
    """Kennungen fertiger Versionen außer aktiver und eigener, sortiert.

    Ein ungültiger Marker bricht ab, auch bei aktiver oder eigener
    Version.
    """
    ids = []
    for root in finished_folders(data / VERSIONS):
        try:
            runtime = read_runtime(root / "venv")
        except RuntimeVersionError as exc:
            raise CleanupError(f"{root}: {exc}") from exc
        ids.append(runtime.id)
    try:
        active = active_version(data / CURRENT)
    except RuntimeVersionError as exc:
        raise CleanupError(str(exc)) from exc
    keep = {own, None if active is None else active.name}
    return [version_id for version_id in ids if version_id not in keep]


def running_versions(lines: Iterable[str]) -> set[str]:
    """Kennungen aus ``/versions/ID/`` in den Befehlszeilen."""
    return {
        match.group(1)
        for line in lines
        for match in RUNNING.finditer(line)
    }


def list_commands() -> list[str]:
    """Befehlszeilen aller Prozesse aus ``ps``.

    Meldungen enthalten nie die Ausgabe von ``ps``.
    """
    try:
        ps = local["ps"]["-A", "-ww", "-o", "args="]
        with local.cwd(data_dir(os.environ)):
            _, stdout, _ = ps.run(retcode=0, timeout=PS_TIMEOUT_S)
    except CommandNotFound:
        raise CleanupError("ps nicht gefunden") from None
    except ProcessTimedOut:
        raise CleanupError(
            f"ps: keine Antwort binnen {PS_TIMEOUT_S} s"
        ) from None
    except ProcessExecutionError as exc:
        raise CleanupError(f"ps: Exitstatus {exc.retcode}") from None
    except RuntimeVersionError as exc:
        raise CleanupError(str(exc)) from exc
    return stdout.splitlines()


def run_entries(
    runs: Path, folders: Sequence[Path]
) -> Iterator[tuple[str, RunStore]]:
    """Läufe als ``(Bezeichnung, Ablage)``: ``REPO/RUN`` unter ``runs``
    (falls vorhanden), ``DIR/RUN`` je Ordner der Liste."""
    if runs.exists():
        for repo, store in run_stores(runs):
            yield f"{repo}/{store.run_id}", store
    for folder in folders:
        for store in folder_stores(folder):
            yield f"{folder}/{store.run_id}", store


def held_versions(
    stores: Iterable[tuple[str, RunStore]], candidates: Sequence[str]
) -> dict[str, str]:
    """Kandidaten, die ein nicht beendeter Lauf hält: ``{ID: Lauf}``.

    Gelesen werden nur Einträge mit ``manifest.json``; der Datensatz
    nur, wenn das Manifest einen Kandidaten nennt.
    """
    held: dict[str, str] = {}
    try:
        for label, store in stores:
            if not store.manifest_path.exists():
                continue
            version_id = manifest_version(store)
            if version_id not in candidates:
                continue
            # Jeder Datensatz wird geprüft; die Bezeichnung nennt den
            # ersten haltenden Lauf.
            if not run_finished(store):
                held.setdefault(version_id, label)
    except OSError as exc:
        reason = exc.strerror or "nicht lesbar"
        raise CleanupError(f"{exc.filename}: {reason}") from exc
    return held


def manifest_version(store: RunStore) -> str | None:
    """``manifest.runtime`` eines Laufs; Fehler mit Pfad, Feldpfad."""
    try:
        manifest = store.load_manifest()
    except RunStoreError as exc:
        raise CleanupError(f"{store.run_dir}: {exc}") from exc
    try:
        return recorded_runtime(manifest)
    except RuntimeVersionError as exc:
        raise CleanupError(f"{store.run_dir}/{exc}") from exc


def run_finished(store: RunStore) -> bool:
    """Datensatz vorhanden und Status ``finished``."""
    try:
        record = store.load_record()
    except RunStoreError as exc:
        raise CleanupError(str(exc)) from exc
    if record is None:
        return False
    error = first_error(RUN_STATUS, record)
    if error is not None:
        parts = field_parts(error, record, RUN_STATUS.schema)
        path = ".".join(parts) or "(Wurzel)"
        raise CleanupError(f"{store.record_path}: {path}")
    return record["status"] == FINISHED


def remove_version(root: Path) -> None:
    """Erst den Marker, dann den Ordner löschen.

    Ohne Marker ist die Version nie mehr wählbar, auch wenn ``rmtree``
    danach scheitert.
    """
    try:
        (root / MARKER).unlink()
        shutil.rmtree(root)
    except OSError as exc:
        reason = exc.strerror or "nicht löschbar"
        raise CleanupError(f"{root}: {reason}") from exc


def main() -> int:
    try:
        runtime = process_runtime(sys.prefix)
        lines = clean(
            data_dir(os.environ),
            runs_root(),
            None if runtime is None else runtime.id,
            list_commands,
        )
    except (CleanupError, RuntimeVersionError) as error:
        print(f"runtime_cleanup: {error}", file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
