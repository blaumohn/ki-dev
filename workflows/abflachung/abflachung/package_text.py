"""Paketdatei einer Menschnachricht für die Phase series (rein).

Die Datei nennt die Kennung der Nachricht, die vorige Agentennachricht
mit Einheiten ``K1`` … und die Nachricht mit Einheiten ``E1`` …, je
Nummer, Klasse (bei Selbstzitaten „eigen, Selbstzitat“) und Wortlaut
auf einer Zeile. Maßgeblich bleibt
``einheiten.jsonl``; die Datei wird daraus erzeugt.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from .contract import SELF_QUOTE
from .units_contract import POSITION_DIGITS

OWN_PREFIX = "E"
CONTEXT_PREFIX = "K"
# Name jeder Paketdatei; nur solche Dateien gehören units.
PACKAGE_NAME = re.compile(rf"[0-9]{{{POSITION_DIGITS}}}\.md")


def package_name(message: Mapping) -> str:
    """Dateiname mit der Position und führenden Nullen, damit die
    Pfadordnung der Positionsfolge entspricht."""
    return f"{message['position']:0{POSITION_DIGITS}d}.md"


def package_text(
    message: Mapping,
    einheiten: Sequence[Mapping],
    previous: Mapping | None,
    previous_units: Sequence[Mapping],
) -> str:
    """Text der Paketdatei zu ``message``; ``previous`` ist die vorige
    Agentennachricht oder ``None``."""
    lines = [f"# Nachricht {message['kennung']}", ""]
    if previous is not None:
        lines += [
            f"## Vorige Agentennachricht {previous['kennung']}",
            "",
            *_unit_lines(CONTEXT_PREFIX, previous, previous_units),
            "",
        ]
    lines += [
        f"## Nachricht {message['kennung']}",
        "",
        *_unit_lines(OWN_PREFIX, message, einheiten),
    ]
    return "\n".join(lines) + "\n"


def _unit_lines(
    prefix: str, message: Mapping, einheiten: Sequence[Mapping]
) -> list[str]:
    text = message["text"]
    return [
        f"{prefix}{unit['nr']} [{_label(unit)}] "
        f"{text[unit['von'] : unit['bis']]}"
        for unit in einheiten
    ]


def _label(unit: Mapping) -> str:
    if unit.get("vermerk") == SELF_QUOTE:
        return f"{unit['klasse']}, Selbstzitat"
    return unit["klasse"]
