"""Agent-Images, die nicht beendete Läufe aller Repos festhalten.

Interne Schnittstelle für das Aufräumen in scripts/agent-container:
Ein Lauf hält das Image aus ``data.task.agent_image``, bis sein Status
``finished`` ist; ``resume`` braucht genau diesen Tag. Gelesen wird nur
der Datensatz. Der Bau ruft das Modul auch mit dem python3-Ersatz von
``host_python`` auf, deshalb importiert es außer jsonschema kein
Fremdpaket. Datensätze des gelöschten alten Ausführers erkennt es an
``schema_version``; sie halten kein Image.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from ki_dev.flow.binding import BindingError, validate
from ki_dev.run_folders import run_stores
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.record_contract import AGENT_IMAGE, RECORD_SCHEMA
from ki_dev.xdg_paths import runs_root

FINISHED = "finished"

HELD_RECORD = {
    **RECORD_SCHEMA,
    "required": [*RECORD_SCHEMA["required"], "status"],
    "properties": {
        **RECORD_SCHEMA["properties"],
        "data": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "object",
                    "properties": {"agent_image": AGENT_IMAGE},
                },
            },
        },
    },
}
"""Datensatz, soweit das Aufräumen ihn liest: Status und das optionale
festgehaltene Image."""

LEGACY_RECORD = {
    "type": "object",
    "required": ["schema_version", "run", "pending", "data"],
    "additionalProperties": False,
    "properties": {
        "schema_version": {"const": 4},
        "run": {"type": "object", "required": ["state", "history"]},
        "pending": {},
        "data": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "object",
                    "properties": {"agent_image": {"not": {}}},
                },
            },
        },
    },
}
"""Datensatz des alten Ausführers (``flow_ops/implement/record.py``,
gelöscht mit 6fb726d9): ohne ``status``, mit ``schema_version`` 4. Er
schrieb ``task.agent_image`` nie und hält daher kein Image."""

RECORD = {
    "if": {"required": ["schema_version"]},
    "then": LEGACY_RECORD,
    "else": HELD_RECORD,
}
"""Heutiger Vertrag, für Datensätze mit ``schema_version`` das
Altformat."""


@dataclass(frozen=True, order=True)
class HeldImage:
    image: str
    repo: str
    run_id: str


class UnreadableRecord(Exception):
    """Laufdaten nicht lesbar oder außerhalb ihres Vertrags."""

    def __init__(self, path: Path, reason: str) -> None:
        super().__init__(f"{path}: {reason}")
        self.path = path
        self.reason = reason


def held_images(root: Path) -> list[HeldImage]:
    """Gehaltene Images aller Läufe unter ``root``, sortiert.

    Fehlt ``root``, lief noch nie ein Lauf, und kein Lauf hält ein
    Image. Jeder andere Lesefehler bricht mit :class:`UnreadableRecord`
    ab.
    """
    return sorted(_read_held(root))


def _read_held(root: Path) -> Iterator[HeldImage]:
    try:
        if not root.exists():
            return
        for repo, store in run_stores(root):
            held = _held_by(repo, store)
            if held is not None:
                yield held
    except OSError as exc:
        raise UnreadableRecord(
            Path(exc.filename or root), exc.strerror or "nicht lesbar"
        ) from exc


def _held_by(repo: str, store: RunStore) -> HeldImage | None:
    record = _load_record(store)
    if record is None or _is_legacy(record):
        return None
    if record["status"] == FINISHED:
        return None
    image = record["data"].get("task", {}).get("agent_image")
    if image is None:
        return None
    reference = image_reference(image)
    if reference is None:
        return None
    return HeldImage(reference, repo, store.run_id)


def _is_legacy(record: dict) -> bool:
    """Geprüfter Datensatz im Altformat (:data:`LEGACY_RECORD`)."""
    return "schema_version" in record


def _load_record(store: RunStore) -> dict | None:
    """Geprüfter Datensatz; ``None`` für Einträge ohne Datensatz
    (Sperrdateien, Läufe vor dem ersten Schritt)."""
    path = store.record_path
    try:
        record = store.load_record()
        if record is not None:
            validate(
                record, RECORD, str(path), property_paths=True
            )
    except BindingError as exc:
        # Die Meldung beginnt mit dem Pfad; es bleibt der Feldpfad.
        raise UnreadableRecord(
            path, str(exc).removeprefix(f"{path}.")
        ) from exc
    except RunStoreError as exc:
        raise UnreadableRecord(path, _store_reason(exc)) from exc
    except OSError as exc:
        raise UnreadableRecord(
            path, exc.strerror or "nicht lesbar"
        ) from exc
    return record


def _store_reason(error: RunStoreError) -> str:
    """Grund ohne den Pfad, den RunStore in den Text schreibt; andere
    Fehler der Ablage bleiben unverändert sichtbar."""
    for kind, reason in _STORE_REASONS:
        if isinstance(error.__cause__, kind):
            return reason
    raise error


_STORE_REASONS = (
    (json.JSONDecodeError, "ungültiges JSON"),
    (UnicodeDecodeError, "ungültige Kodierung"),
    # Lauf zwischen Prüfung und Lesen entfernt
    (FileNotFoundError, "verschwunden"),
)


def image_reference(name: str) -> str | None:
    """``Repository:Tag`` wie in ``docker image ls``.

    Ohne Tag gilt wie bei Docker ``latest``; ein Doppelpunkt vor dem
    letzten ``/`` gehört zum Registry-Port. Verweise mit Digest (``@``)
    lassen sich keinem Tag zuordnen und halten keinen.
    """
    if "@" in name:
        return None
    if ":" in name.rsplit("/", 1)[-1]:
        return name
    return f"{name}:latest"


def main(argv: list[str] | None = None) -> int:
    """Je gehaltenem Image ``IMAGE<TAB>REPO/RUN_ID`` auf stdout."""
    parser = argparse.ArgumentParser(
        prog="python -m ki_dev.runner.held_images",
        description="Gibt die Agent-Images nicht beendeter Läufe aus.",
    )
    parser.add_argument("root", nargs="?", type=Path)
    args = parser.parse_args(argv)
    root = runs_root() if args.root is None else args.root
    try:
        held = held_images(root)
    except UnreadableRecord as exc:
        print(f"held_images: {exc}", file=sys.stderr)
        return 1
    for entry in held:
        print(f"{entry.image}\t{entry.repo}/{entry.run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
