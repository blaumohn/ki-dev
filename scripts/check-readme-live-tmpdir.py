"""Prüft die Vorfahren des aufgelösten TMPDIR auf Beads-Projekte."""

import sys
from pathlib import Path

PROJECT_FILES = ("config.yaml", "metadata.json", "redirect")


def main(raw_path: str) -> None:
    if not raw_path:
        sys.exit("readme-live: README_LIVE_TMPDIR ist leer.")
    temp_dir = Path(raw_path).resolve()
    for directory in (temp_dir, *temp_dir.parents):
        beads = directory / ".beads"
        if any((beads / name).exists() for name in PROJECT_FILES):
            sys.exit(
                f"readme-live: Beads-Verzeichnis in {directory}. "
                "README_LIVE_TMPDIR auf einen Docker-freigegebenen "
                "Pfad setzen."
            )
    print(temp_dir)


if __name__ == "__main__":
    main(sys.argv[1])
