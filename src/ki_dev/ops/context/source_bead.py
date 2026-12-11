"""Angaben eines Quellen-Beads, die die Auflösung eines Verweises
braucht: Typ, Sitzung und gewählter Stand."""

from __future__ import annotations

from dataclasses import dataclass

# Vertrag der gelesenen Felder; ``metadata`` und ``handoff`` prüft
# schon das Metadatenschema des Lesers. ``external_ref`` darf fehlen
# oder leer sein (Quelle ohne Sitzung).
SOURCE_SCHEMA = {
    "type": "object",
    "properties": {
        "issue_type": {"type": "string"},
        "external_ref": {"type": ["string", "null"]},
        "metadata": {
            "properties": {
                "handoff": {
                    "properties": {"source_key": {"type": "string"}}
                }
            }
        },
    },
}


@dataclass(frozen=True)
class SourceBead:
    """``source_key`` stammt aus ``metadata.handoff.source_key``."""

    issue_type: str | None
    external_ref: str | None
    source_key: str | None


def source_bead(raw: dict) -> SourceBead:
    """Angaben aus einem nach :data:`SOURCE_SCHEMA` geprüften Bead."""
    handoff = raw.get("metadata", {}).get("handoff", {})
    return SourceBead(
        raw.get("issue_type"),
        raw.get("external_ref"),
        handoff.get("source_key"),
    )
