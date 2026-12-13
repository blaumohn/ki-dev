"""Dateien des Pakets lesen und ersetzen (Ein- und Ausgabe)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .contract import ContractError

# Ablage der Phasen unter dem Arbeitsordner.
DATA = "daten"
MESSAGES = "nachrichten.jsonl"
SEGMENTS = "abschnitte.jsonl"
UNITS = "einheiten.jsonl"
PACKAGES = "pakete"
STARTS = "ausgang"


def read_jsonl(path: Path) -> list:
    """Zeilen einer JSONL-Datei; Fehler nennen Dateiname und Zeile."""
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ContractError(
            f"{path.name}: {type(exc).__name__}"
        ) from None
    # Nur an \n trennen: splitlines trennt auch an U+2028 im Text.
    lines = content.removesuffix("\n").split("\n") if content else []
    records = []
    for number, line in enumerate(lines, start=1):
        try:
            records.append(json.loads(line))
        except ValueError:
            raise ContractError(
                f"{path.name}: Zeile {number}: kein JSON"
            ) from None
    return records


def write_file(path: Path, content: str) -> None:
    """Über eine Nachbardatei ersetzen, damit keine halbe Datei
    stehen bleibt."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(content, encoding="utf-8")
    os.replace(partial, path)
