"""Strukturprüfung eines Deltas gegen den Stand davor (rein).

Reihenfolge: Schema samt Register, Nachricht des Deltas, Stellen und
kontext, Ziele und Bezüge; danach jede berührte Aussage mit allen
Stellen gegen die Abschnitte ihrer Nachrichten und zuletzt die
Abdeckung der eigenen Abschnitte. Spätere Stufen laufen nur, wenn die
früheren keinen Befund ergeben, weil sie deren Struktur voraussetzen.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence

from .contract import SELF_QUOTE
from .state import apply_delta, assign_ids, resolve
from .state_contract import (
    CONTEXT_PLACES,
    DELTA,
    NEW_PLACES,
    TARGETS,
    Finding,
    place_id,
    places,
    schema_findings,
)


def check_delta(
    stand: Mapping,
    abschnitte: Sequence[Mapping],
    nachrichten: Sequence[Mapping],
    delta: object,
) -> list[Finding]:
    """Befunde zu ``delta``; leer, wenn es angewendet werden darf."""
    findings = schema_findings(DELTA, delta)
    if findings:
        return findings
    messages = {message["kennung"]: message for message in nachrichten}
    own = messages.get(delta["nachricht"])
    if own is None or own["rolle"] != "user":
        return [
            Finding(
                None,
                "nachricht",
                delta["nachricht"],
                ": keine Menschnachricht im Bestand",
            )
        ]
    findings = [
        *_new_place_findings(delta, own),
        *_context_findings(delta, own, messages),
        *_target_findings(stand, delta),
    ]
    if findings:
        return findings
    findings = _relation_findings(stand, delta)
    if findings:
        return findings
    segments = _by_message(abschnitte)
    positions = {
        key: message["position"] for key, message in messages.items()
    }
    after = apply_delta(stand, delta, positions)
    return [
        *_statement_findings(stand, after, delta, segments),
        *_coverage_findings(delta, own, segments[own["kennung"]]),
    ]


def _new_place_findings(delta, own) -> Iterator[Finding]:
    for index, path, place in places(delta, NEW_PLACES):
        if place["nachricht"] != own["kennung"]:
            rule = ": nicht in der Nachricht des Deltas"
        else:
            rule = _span_rule(place, own)
        if rule:
            yield Finding(index, path, place_id(place), rule)


def _context_findings(delta, own, messages) -> Iterator[Finding]:
    for index, path, place in places(delta, CONTEXT_PLACES):
        message = messages.get(place["nachricht"])
        if message is None:
            rule = ": Nachricht fehlt im Bestand"
        elif message["position"] >= own["position"]:
            rule = ": nicht älter als die Nachricht des Deltas"
        else:
            rule = _span_rule(place, message)
        if rule:
            yield Finding(index, path, place_id(place), rule)


def _span_rule(place, message) -> str | None:
    if place["von"] < place["bis"] <= len(message["text"]):
        return None
    return ": außerhalb der Länge der Nachricht"


def _target_findings(stand, delta) -> Iterator[Finding]:
    known = {item["id"] for item in stand["aussagen"]}
    for index, operation in enumerate(delta["operationen"]):
        if operation["op"] != "neu":
            continue
        key = operation["schluessel"]
        if key in known:
            yield Finding(
                index,
                f"operationen.{index}.schluessel",
                key,
                ": doppelt",
            )
        known.add(key)
    for index, path, target in _targets(delta):
        if target not in known:
            yield Finding(index, path, target, ": Ziel unbekannt")


def _targets(delta) -> Iterator[tuple[int, str, str]]:
    for index, operation in enumerate(delta["operationen"]):
        prefix = f"operationen.{index}"
        for field in TARGETS.get(operation["op"], ()):
            yield index, f"{prefix}.{field}", operation[field]
        if operation["op"] == "neu":
            for number, relation in enumerate(
                operation["aussage"]["bezug"]
            ):
                path = f"{prefix}.aussage.bezug.{number}.ziel"
                yield index, path, relation["ziel"]


def _relation_findings(stand, delta) -> list[Finding]:
    """Bezüge zeigen nicht auf die eigene Aussage und gibt es noch
    nicht."""
    ids = assign_ids(stand, delta)
    present = {
        (item["id"], relation["art"], relation["ziel"])
        for item in stand["aussagen"]
        for relation in item["bezug"]
    }
    findings = []
    for index, path, source, kind, target in _relations(delta, ids):
        if source == target:
            rule = ": Quelle gleich Ziel"
        elif (source, kind, target) in present:
            rule = ": Bezug vorhanden"
        else:
            present.add((source, kind, target))
            continue
        findings.append(Finding(index, path, target, rule))
    return findings


def _relations(delta, ids) -> Iterator[tuple[int, str, str, str, str]]:
    """Neue Bezüge in Anwendungsreihenfolge: erst aus ``neu``, dann
    aus ``bezug``."""
    operations = list(enumerate(delta["operationen"]))
    for index, operation in operations:
        if operation["op"] == "neu":
            source = ids[operation["schluessel"]]
            for number, relation in enumerate(
                operation["aussage"]["bezug"]
            ):
                path = f"operationen.{index}.aussage.bezug.{number}"
                target = resolve(relation["ziel"], ids)
                yield index, path, source, relation["art"], target
    for index, operation in operations:
        if operation["op"] == "bezug":
            yield (
                index,
                f"operationen.{index}",
                resolve(operation["quelle"], ids),
                operation["art"],
                resolve(operation["ziel"], ids),
            )


def _statement_findings(stand, after, delta, segments) -> list[Finding]:
    """Jede Aussage aus ``neu`` oder ``aendern`` mit allen Stellen."""
    ids = assign_ids(stand, delta)
    touched: dict[str, int] = {}
    for index, operation in enumerate(delta["operationen"]):
        if operation["op"] == "neu":
            touched.setdefault(ids[operation["schluessel"]], index)
        elif operation["op"] == "aendern":
            touched.setdefault(resolve(operation["ziel"], ids), index)
    statements = {item["id"]: item for item in after["aussagen"]}
    findings = []
    for statement_id, index in touched.items():
        rule = _authorship_rule(statements[statement_id], segments)
        if rule:
            path = f"operationen.{index}"
            findings.append(Finding(index, path, statement_id, rule))
    return findings


def _authorship_rule(statement, segments) -> str | None:
    """Urheber mensch nur in eigenen Abschnitten; selbstzitat genau
    dann, wenn alle Stellen in Selbstzitaten liegen."""
    if statement["urheber"] != "mensch":
        return None
    stellen = statement["stellen"]
    if not all(_inside(place, segments, _is_own) for place in stellen):
        return ": Urheber mensch außerhalb eigener Abschnitte"
    if all(
        _inside(place, segments, _is_self_quote) for place in stellen
    ):
        expected = True
    elif not any(
        _touches(p, segments, _is_self_quote) for p in stellen
    ):
        expected = False
    else:
        return ": Stellen teils in, teils außerhalb von Selbstzitaten"
    if statement["selbstzitat"] != expected:
        return ": selbstzitat widerspricht den Abschnitten"
    return None


def _is_own(segment) -> bool:
    return segment["klasse"] == "eigen"


def _is_self_quote(segment) -> bool:
    return segment.get("vermerk") == SELF_QUOTE


def _overlapping(place, segments) -> list[Mapping]:
    return [
        segment
        for segment in segments[place["nachricht"]]
        if segment["von"] < place["bis"]
        and place["von"] < segment["bis"]
    ]


def _inside(place, segments, accept: Callable[[Mapping], bool]) -> bool:
    """Die Abschnitte überdecken jede Nachricht lückenlos; die Stelle
    liegt also genau dann in angenommenen (auch benachbarten)
    Abschnitten, wenn jeder berührte angenommen ist."""
    touched = _overlapping(place, segments)
    return bool(touched) and all(accept(segment) for segment in touched)


def _touches(
    place, segments, accept: Callable[[Mapping], bool]
) -> bool:
    return any(
        accept(segment) for segment in _overlapping(place, segments)
    )


def _coverage_findings(delta, own, own_segments) -> Iterator[Finding]:
    """Jedes Nicht-Leerraum-Zeichen eigener Abschnitte liegt in einer
    neuen Stelle des Deltas; kontext deckt nichts."""
    text = own["text"]
    covered = bytearray(len(text))
    for _, _, place in places(delta, NEW_PLACES):
        covered[place["von"] : place["bis"]] = b"\1" * (
            place["bis"] - place["von"]
        )
    for segment in own_segments:
        if _is_own(segment) and any(
            not covered[i] and not text[i].isspace()
            for i in range(segment["von"], segment["bis"])
        ):
            yield Finding(
                None,
                "operationen",
                place_id(segment),
                ": eigener Abschnitt nicht abgedeckt",
            )


def _by_message(abschnitte) -> dict[str, list[Mapping]]:
    grouped: dict[str, list[Mapping]] = defaultdict(list)
    for segment in abschnitte:
        grouped[segment["nachricht"]].append(segment)
    return grouped
