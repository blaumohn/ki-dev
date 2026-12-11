"""Transkriptdateien einer Sitzung finden und ihren Stand zuordnen.

Neutrales Modul ohne Adapter-Import: Quellenprüfung und Kontextbausteine
(``ki_dev.ops``) finden Snapshots darüber, ohne das Snapshot-Format zu
laden. Dateinamen legt ``session_snapshot_store`` fest
(``<Beginn>_<Titel>_<sid8>[-<Digest>|-teilN].jsonl``); Zeile 1 ist der
Kopf ``transcript_meta`` mit ``source_digest``.
"""

from __future__ import annotations

import glob
import json
import re
from pathlib import Path

_DIGEST = re.compile(r"[0-9a-f]{64}")


def session_snapshots(directory: Path, session: str) -> list[Path]:
    """Alle Snapshots der Sitzung ``session`` (Kurz-ID), sortiert:
    Grundstand, Stände mit Digest-Suffix und Teile. Ohne Ordner leer."""
    name = glob.escape(session)
    return sorted(
        {
            *directory.glob(f"*_{name}.jsonl"),
            *directory.glob(f"*_{name}-*.jsonl"),
        }
    )


def key_digest(key: str) -> str | None:
    """Prüfsumme aus einem ``source_key`` der Form
    ``<Agent>:<sid8>:<64 Hex>:<Parser>``; ``None`` bei anderer Form."""
    parts = key.split(":")
    if len(parts) != 4 or not all(parts):
        return None
    return parts[2] if _DIGEST.fullmatch(parts[2]) else None


def snapshot_digest(path: Path) -> str | None:
    """``source_digest`` aus der Kopfzeile eines Snapshots; ``None``,
    wenn der Kopf keinen nennt (Altformat)."""
    with path.open(encoding="utf-8") as handle:
        head = json.loads(handle.readline())
    if not isinstance(head, dict):
        return None
    digest = head.get("source_digest")
    return digest if isinstance(digest, str) else None
