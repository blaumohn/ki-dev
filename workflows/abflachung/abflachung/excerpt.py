"""Stand-Ausschnitt für die Abflachungsrolle (rein).

Der Ausschnitt nennt je Aussage des Stands Kennung, Art, Urheber,
Selbstzitat, Text und Bezüge, aber keine Stellen: Die Rolle sieht nur
die Paketdatei, nicht die Nachrichten, auf die Stellen zeigen. Eine
Auswahl nach Relevanz gibt es nicht; der Ausschnitt enthält alle
Aussagen.
"""

from __future__ import annotations

from collections.abc import Mapping

EMPTY_NOTE = "(noch keine Aussagen)"


def stand_excerpt(stand: Mapping, kennung: str) -> str:
    """Ausschnitt des Stands vor der Nachricht ``kennung``."""
    lines = [f"# Stand vor Nachricht {kennung}", ""]
    statements = stand["aussagen"]
    if not statements:
        lines.append(EMPTY_NOTE)
    for statement in statements:
        lines += [*_statement(statement), ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def _statement(statement: Mapping) -> list[str]:
    quote = "ja" if statement["selbstzitat"] else "nein"
    relations = ", ".join(
        f"{relation['art']} {relation['ziel']}"
        for relation in statement["bezug"]
    )
    return [
        f"{statement['id']} [{statement['art']}, "
        f"{statement['urheber']}, selbstzitat {quote}]",
        f"Text: {statement['text']}",
        f"Bezüge: {relations or 'keine'}",
    ]
