"""Prüfsumme des Pakets ki_dev: ``python -m ki_dev.package_digest``.

Der Container-Lauf vergleicht damit die Fassung von ki-dev im Container
mit der des steuernden Prozesses. Nur Standardbibliothek, damit auch
eine abweichende Fassung im Container das Modul ausführen kann.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent


def package_digest(root: Path) -> str:
    """sha256 über die sortierten relativen Pfade und Inhalte aller
    Dateien unter ``root``, ohne ``__pycache__``.

    Je Datei gehen Pfad, ein Trennbyte und die Summe des Inhalts ein;
    so ändern Name und Inhalt die Summe jeweils eindeutig.
    """
    files = sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.relative_to(root).parts
    )
    total = hashlib.sha256()
    for relative in files:
        total.update(relative.encode("utf-8") + b"\0")
        content = (root / relative).read_bytes()
        total.update(hashlib.sha256(content).digest())
    return total.hexdigest()


def main() -> None:
    print(json.dumps({
        "path": str(PACKAGE_DIR),
        "sha256": package_digest(PACKAGE_DIR),
    }))


if __name__ == "__main__":
    main()
