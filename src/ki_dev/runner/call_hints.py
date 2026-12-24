"""Hinweise aus dem Werkzeugprotokoll eines Turns für Ergebnisdatei
und Logzeile des Aufrufs.

Ein Hinweis ändert den Status nicht und fehlt ohne Befund. Gemeldet
werden nur Namen und Pfade, nie Inhalte oder Befehlstexte.
"""

from __future__ import annotations

from ki_dev.adapter.executors.contract import TurnResult


def hint_fields(result: TurnResult | None) -> dict[str, object]:
    """Felder der Ergebnisdatei, nur für vorhandene Befunde."""
    if result is None:
        return {}
    fields: dict[str, object] = {}
    if result.denied_tools:
        fields["denied_tools"] = list(result.denied_tools)
    if result.raw_sessions_read:
        fields["raw_sessions_read"] = {
            "count": len(result.raw_sessions_read),
            "paths": list(result.raw_sessions_read),
        }
    return fields


def hint_log(result: TurnResult) -> str:
    """Schluss der Logzeile, leer ohne Befund."""
    parts = []
    if result.denied_tools:
        denied = ", ".join(result.denied_tools)
        parts.append(f", verweigerte Werkzeuge: {denied}")
    if result.raw_sessions_read:
        paths = ", ".join(result.raw_sessions_read)
        count = len(result.raw_sessions_read)
        parts.append(f", Roh-Sitzungen gelesen: {count} ({paths})")
    return "".join(parts)
