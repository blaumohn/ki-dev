"""Einheiten je Nachricht ohne KI (rein).

Eine Einheit ist ein Satz, ein Listenpunkt oder eine Zeile und
überschreitet nie eine Abschnittsgrenze. Grenzen liegen an Abschnitts-
grenzen, Zeilenenden und nach ``.``, ``!`` oder ``?`` vor Leerraum;
die Ziffer einer Aufzählung (``1.``) am Zeilenanfang ist kein Satzende.
Einheiten tragen keinen Rand-Leerraum und sind nie leer, so liegt jedes
Nicht-Leerraum-Zeichen in genau einer Einheit. Das Modell nennt nur
deren Nummern; die Stellen setzt die Maschine ein.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence

AGENT = "agent"
# Zeichen, an denen str.splitlines trennt; Einheiten enthalten keines.
_LINE_ENDS = "\n\r\v\f\x1c\x1d\x1e\x85  "
_SENTENCE_END = re.compile(r"[.!?](?=\s)")
_ENUMERATOR = re.compile(r"[ \t]*[0-9]+[.)]")


def units(text: str, abschnitte: Sequence[Mapping]) -> list[dict]:
    """Einheiten ``{nr, von, bis, klasse}`` von ``text``, ``nr`` ab 1,
    mit dem Vermerk des Abschnitts; ``abschnitte`` überdecken ``text``
    lückenlos und tragen ``von``, ``bis``, ``klasse`` und optional
    ``vermerk``."""
    found = []
    for segment in abschnitte:
        for von, bis in _pieces(text, segment["von"], segment["bis"]):
            von, bis = _trimmed(text, von, bis)
            if von < bis:
                found.append(
                    {
                        "nr": len(found) + 1,
                        "von": von,
                        "bis": bis,
                        "klasse": segment["klasse"],
                    }
                    | _note(segment)
                )
    return found


def _note(segment: Mapping) -> dict:
    """Vermerk des Abschnitts (``selbstzitat``), falls vorhanden."""
    return (
        {"vermerk": segment["vermerk"]} if "vermerk" in segment else {}
    )


def agent_units(text: str) -> list[dict]:
    """Einheiten einer Agentennachricht: ein Bereich, Klasse
    ``agent``."""
    return units(text, [{"von": 0, "bis": len(text), "klasse": AGENT}])


def previous_agent(
    nachrichten: Sequence[Mapping], message: Mapping
) -> Mapping | None:
    """Vorige Agentennachricht: die jüngste Agentennachricht mit
    kleinerer Position als ``message``; ``None``, wenn es keine gibt."""
    older = [
        other
        for other in nachrichten
        if other["rolle"] == "assistant"
        and other["position"] < message["position"]
    ]
    return max(older, key=lambda other: other["position"], default=None)


def _pieces(text: str, von: int, bis: int) -> Iterator[tuple[int, int]]:
    """Teilbereiche zwischen Zeilenenden und Satzenden."""
    start = von
    for cut in _cuts(text, von, bis):
        yield start, cut
        start = cut
    yield start, bis


def _cuts(text: str, von: int, bis: int) -> Iterator[int]:
    for index in range(von, bis):
        if text[index] in _LINE_ENDS or _sentence_end(text, index):
            yield index + 1


def _sentence_end(text: str, index: int) -> bool:
    return bool(_SENTENCE_END.match(text, index)) and not _enumerator(
        text, index
    )


def _enumerator(text: str, index: int) -> bool:
    """Der Punkt bei ``index`` schließt die Ziffer einer Aufzählung am
    Zeilenanfang ab, auch wenn der Abschnitt mitten in der Zeile
    beginnt."""
    begin = index
    while begin > 0 and text[begin - 1] not in _LINE_ENDS:
        begin -= 1
    return _ENUMERATOR.fullmatch(text, begin, index + 1) is not None


def _trimmed(text: str, von: int, bis: int) -> tuple[int, int]:
    while von < bis and text[von].isspace():
        von += 1
    while bis > von and text[bis - 1].isspace():
        bis -= 1
    return von, bis
