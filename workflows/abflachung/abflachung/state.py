"""Ein geprüftes Delta auf den Stand anwenden (rein).

``neu`` wird vor den übrigen Operationen angelegt; die Kennungen
folgen der Operationsreihenfolge ab der nächsten freien Nummer, damit
``aendern`` und ``bezug`` jeden lokalen Schlüssel des Deltas
erreichen. ``bereits_enthalten`` und ``kein_inhalt`` ändern den Stand
nicht. Der Stand enthält keine Vorwerte.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping

EMPTY = {"aussagen": []}


def apply_delta(
    stand: Mapping, delta: Mapping, positions: Mapping[str, int]
) -> dict:
    """Neuer Stand nach ``delta``; ``positions`` ordnet Kennungen von
    Nachrichten ihre Position zu."""
    ids = assign_ids(stand, delta)
    statements = {
        item["id"]: copy.deepcopy(item) for item in stand["aussagen"]
    }
    for operation in delta["operationen"]:
        if operation["op"] == "neu":
            new_id = ids[operation["schluessel"]]
            statements[new_id] = _created(
                operation["aussage"], new_id, ids
            )
    for operation in delta["operationen"]:
        if operation["op"] == "aendern":
            _change(
                statements[resolve(operation["ziel"], ids)], operation
            )
        elif operation["op"] == "bezug":
            source = statements[resolve(operation["quelle"], ids)]
            source["bezug"].append(
                {
                    "art": operation["art"],
                    "ziel": resolve(operation["ziel"], ids),
                }
            )
    return order_stand(statements.values(), positions)


def assign_ids(stand: Mapping, delta: Mapping) -> dict[str, str]:
    """Lokale Schlüssel der ``neu``-Operationen auf fortlaufende
    Kennungen."""
    numbers = [int(item["id"][2:]) for item in stand["aussagen"]]
    following = max(numbers, default=0) + 1
    ids = {}
    for operation in delta["operationen"]:
        if operation["op"] == "neu":
            ids[operation["schluessel"]] = f"A-{following:04d}"
            following += 1
    return ids


def resolve(target: str, ids: Mapping[str, str]) -> str:
    """Kennung eines Ziels: lokaler Schlüssel oder schon Kennung."""
    return ids.get(target, target)


def order_stand(statements, positions: Mapping[str, int]) -> dict:
    """Stand in fester Ordnung: Aussagen nach Kennung, Stellen nach
    (Position, von), Bezüge nach (Ziel, Art)."""

    def place_key(place):
        return positions[place["nachricht"]], place["von"], place["bis"]

    def unique_places(items):
        distinct = {place_key(place): place for place in items}
        return [distinct[key] for key in sorted(distinct)]

    ordered = []
    for item in sorted(statements, key=lambda s: int(s["id"][2:])):
        relations = {(r["ziel"], r["art"]): r for r in item["bezug"]}
        ordered.append(
            {
                "id": item["id"],
                "text": item["text"],
                "art": item["art"],
                "urheber": item["urheber"],
                "selbstzitat": item["selbstzitat"],
                "stellen": unique_places(item["stellen"]),
                "kontext": unique_places(item["kontext"]),
                "bezug": [relations[key] for key in sorted(relations)],
            }
        )
    return {"aussagen": ordered}


def _created(
    statement: Mapping, new_id: str, ids: Mapping[str, str]
) -> dict:
    created = copy.deepcopy(dict(statement))
    created["id"] = new_id
    created["bezug"] = [
        {"art": relation["art"], "ziel": resolve(relation["ziel"], ids)}
        for relation in statement["bezug"]
    ]
    return created


def _change(statement: dict, operation: Mapping) -> None:
    statement.update(copy.deepcopy(dict(operation["felder"])))
    statement["stellen"] += copy.deepcopy(operation["stellen"])
    statement["kontext"] += copy.deepcopy(operation["kontext"])
