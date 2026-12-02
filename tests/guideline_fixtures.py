"""Minimale Leitlinien-Quellen für Handoff-Tests in tmp-Projekten.

Unabhängig von den echten Regeltexten: Jeder Abschnitt trägt eine
eindeutige Markierung, an der Tests die Auswahl erkennen.
"""

from __future__ import annotations

import json
from pathlib import Path

from ki_dev.ops.context.guideline_config import load_guideline_sources

REPO = Path(__file__).resolve().parents[1]
SOURCES = load_guideline_sources(REPO)
PHASES = ("map", "graph", "materialize", "implement")


def write_guideline_config(root: Path) -> None:
    target = root / ".ki-dev/config.toml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((REPO / ".ki-dev/config.toml").read_bytes())


def guideline_data(
    prefix: str, phases: tuple[str, ...] = PHASES
) -> dict:
    """Je Schritt ein task- und ein review-Abschnitt plus common;
    ``shared`` steht mehrfach in Listen und muss einmal erscheinen."""
    ids = ["common", "shared"] + [
        f"{phase}-{kind}"
        for phase in phases
        for kind in ("task", "review")
    ]
    return {
        "title": f"Titel {prefix}",
        "permalink": f"/de/{prefix}/",
        "common": ["common", "shared"],
        "roles": {
            f"{phase}.{turn}": {
                "sections": [f"{phase}-task", "shared"]
                + ([f"{phase}-review"] if turn != "write" else []),
            }
            for phase in phases
            for turn in ("write", "review", "again")
        },
        "sections": [
            {
                "id": section_id,
                "text": f"## {prefix} {section_id}\n\n"
                f"- {prefix}:{section_id}",
                # Ein Eintrag mit Seitenklasse deckt den Renderer ab.
                **(
                    {"page_class": "policy-subtitle"}
                    if section_id == "map-review"
                    else {}
                ),
            }
            for section_id in ids
        ],
    }


def write_guidelines(
    root: Path, phases: tuple[str, ...] = PHASES
) -> None:
    """Gültige Fixture-Quellen relativ zu ``root`` ablegen (JSON ist
    gültiges YAML); ``phases`` nennt die Abläufe mit Rollen."""
    write_guideline_config(root)
    for index, source in enumerate(SOURCES):
        target = root / source.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(
                guideline_data(f"Q{index}", phases), ensure_ascii=False
            ),
            encoding="utf-8",
        )
