"""stand.md aus Stand, Bestand, Abschnitten und Deltas (rein).

Abschnitte in fester Folge; ohne Zeitangaben, damit gleiche Eingaben
gleiche Bytes ergeben. Selbstzitate stehen nach der vorläufigen Regel
nur als Verweis, nicht unter der Haltung des Menschen.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .state_contract import NEW_PLACES, place_id, places

SECTIONS = (
    ("Haltung des Menschen", lambda s: _group(s) == "haltung"),
    (
        "Selbstzitate (nur Verweis)",
        lambda s: _group(s) == "selbstzitat",
    ),
    ("Vom Agenten", lambda s: s["urheber"] == "agent"),
    ("Urheber unbekannt", lambda s: s["urheber"] == "unbekannt"),
)


def render_stand(
    stand: Mapping,
    nachrichten: Sequence[Mapping],
    abschnitte: Sequence[Mapping],
    deltas: Sequence[Mapping],
) -> str:
    lines = ["# Stand", ""]
    for title, belongs in SECTIONS:
        chosen = [s for s in stand["aussagen"] if belongs(s)]
        lines += [f"## {title}", ""]
        for statement in chosen:
            lines += _statement(statement)
        if not chosen:
            lines += ["(keine)", ""]
    lines += ["## Nicht verarbeitet", ""]
    lines += _unprocessed(nachrichten, abschnitte, deltas)
    return "\n".join(lines).rstrip("\n") + "\n"


def _group(statement: Mapping) -> str | None:
    if statement["urheber"] != "mensch":
        return None
    return "selbstzitat" if statement["selbstzitat"] else "haltung"


def _statement(statement: Mapping) -> list[str]:
    relations = ", ".join(
        f"{relation['art']} {relation['ziel']}"
        for relation in statement["bezug"]
    )
    return [
        f"### {statement['id']} ({statement['art']})",
        "",
        *(f"> {line}" for line in statement["text"].split("\n")),
        "",
        f"- Bezüge: {relations or '-'}",
        f"- Stellen: {_place_list(statement['stellen'])}",
        f"- Kontext: {_place_list(statement['kontext'])}",
        "",
    ]


def _place_list(items: Sequence[Mapping]) -> str:
    return ", ".join(place_id(place) for place in items) or "-"


def _unprocessed(nachrichten, abschnitte, deltas) -> list[str]:
    """Menschnachrichten ohne Delta und unklare Abschnitte, die keine
    neue Stelle eines Deltas berührt."""
    with_delta = {delta["nachricht"] for delta in deltas}
    users = sorted(
        (m for m in nachrichten if m["rolle"] == "user"),
        key=lambda m: m["position"],
    )
    missing = [
        m["kennung"] for m in users if m["kennung"] not in with_delta
    ]
    touched = [
        place
        for delta in deltas
        for *_, place in places(delta, NEW_PLACES)
    ]
    unclear = [
        place_id(segment)
        for segment in abschnitte
        if segment["klasse"] == "unklar"
        and not any(_overlap(segment, place) for place in touched)
    ]
    return [
        f"- Menschnachrichten ohne Delta: {_listing(missing)}",
        f"- Unklare Abschnitte ohne Stelle: {_listing(unclear)}",
    ]


def _listing(items: Sequence[str]) -> str:
    return ", ".join(items) or "-"


def _overlap(segment: Mapping, place: Mapping) -> bool:
    return (
        segment["nachricht"] == place["nachricht"]
        and segment["von"] < place["bis"]
        and place["von"] < segment["bis"]
    )
