"""Abschnitte je Menschnachricht und Bericht mit Zählungen.

Stufe 1 (:mod:`.markers`) teilt die Nachricht in Bereiche, Stufe 2
(:mod:`.matching`) sucht darin Treffer in älteren Nachrichten. Ein
Treffer in einer Agentennachricht oder in Zeilen einer Datei
(ki-dev-ablauf-urq.19.3) ergibt ``fremdprosa``. Ein Treffer
in einer früheren eigenen Nachricht übernimmt die Klasse der
getroffenen Stelle dort: ``eigen`` mit Vermerk ``selbstzitat``, sonst
deren Klasse ohne Vermerk, bei mehreren Klassen ``unklar``. Ein
Treffer in einer Menschnachricht einer anderen Sitzung ergibt
``unklar``, weil deren Abschnitte nicht bestimmt sind. Die Quelle ist
die Kennung, die früheste gilt. ``stufe`` ist 2 genau dann, wenn ein
Treffer die Klasse bestimmt.

Fremde Quellen (ki-dev-ablauf-urq.19.2) und Dateizeilen kommen
zeitlich verschränkt in den Index: vor jeder eigenen Nachricht alle,
deren Zeit strikt davor liegt. Sind ``sitzungen`` oder ``dateien``
genannt, braucht jede eigene Nachricht eine Zeit. Text ohne Treffer
bleibt ``eigen``; der Bericht nennt dafür den Abgleichsumfang und
``eigen_ohne_treffer``.
"""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Iterable, Mapping, Sequence

from .contract import (
    CLASSES,
    FILE_ROLE,
    MARK_KINDS,
    SELF_QUOTE,
    STAGES,
    ContractError,
    aware_time,
)
from .markers import PLAIN, QUOTE, SHORT, Region, find_marks
from .matching import (
    Dated,
    Foreign,
    Hit,
    Prefilter,
    Source,
    SourceIndex,
    Word,
    words,
)

# Ersatz für Text ohne Treffer je Bereichsart.
_FALLBACK = {QUOTE: "unklar", SHORT: "eigen", PLAIN: "eigen"}


def build_segments(
    messages: Sequence[Mapping], params: Mapping, foreign: Foreign
) -> tuple[list[dict], dict]:
    """Abschnitte aller Menschnachrichten und den Bericht."""
    index = SourceIndex(params["shingle_words"])
    pending = deque(foreign.sources)
    segments: list[dict] = []
    kinds: Counter = Counter()
    for message in sorted(messages, key=lambda m: m["position"]):
        if params["sitzungen"] or params["dateien"]:
            _add_older(index, pending, message)
        found = None
        if message["rolle"] == "user":
            found = _message_segments(message, index, params, kinds)
            check_coverage(found, message)
            segments += found
        index.add(_source(message, found))
    return segments, _report(messages, segments, kinds, foreign)


def session_prefilter(
    messages: Iterable[Mapping], params: Mapping
) -> Prefilter:
    """Vorfilter aus den Wortfolgen aller Menschnachrichten und ihren
    Anführungen, die kürzer als ``shingle_words`` und lang genug für
    einen Treffer sind."""
    k = params["shingle_words"]
    texts, quotes = [], []
    for message in messages:
        if message["rolle"] != "user":
            continue
        text = message["text"]
        texts.append([word.norm for word in words(text)])
        for region in find_marks(text).regions:
            if region.mode not in (QUOTE, SHORT):
                continue
            found = [
                w.norm for w in words(text, region.von, region.bis)
            ]
            if params["quote_min_words"] <= len(found) < k:
                quotes.append(found)
    return Prefilter(k, texts, quotes)


def check_unique_ids(messages: Iterable[Mapping], file: str) -> None:
    """Kennungen und Positionen des Bestands sind eindeutig."""
    for field in ("kennung", "position"):
        seen: set = set()
        for number, message in enumerate(messages, start=1):
            if message[field] in seen:
                raise ContractError(
                    f"{file}: Zeile {number}: {field} doppelt"
                )
            seen.add(message[field])


def check_coverage(
    segments: Sequence[Mapping], message: Mapping
) -> None:
    """Die Abschnitte überdecken die Nachricht lückenlos und ohne
    Überlappung."""
    end = 0
    for segment in segments:
        if segment["von"] != end or segment["bis"] <= segment["von"]:
            break
        end = segment["bis"]
    else:
        if end == len(message["text"]):
            return
    raise ContractError(
        f"Abschnitte von {message['kennung']} überdecken die Nachricht "
        "nicht lückenlos"
    )


def _add_older(
    index: SourceIndex, pending: deque[Dated], message: Mapping
) -> None:
    """Fremde Quellen mit Zeit strikt vor der Nachricht in den Index;
    jede eigene Nachricht braucht dafür eine Zeit."""
    zeit = aware_time(message)
    while pending and pending[0].zeit < zeit:
        index.add(pending.popleft().source)


def _message_segments(message, index, params, kinds) -> list[dict]:
    marks = find_marks(message["text"])
    kinds.update(marks.kinds)
    parts: list[dict] = []
    for region in marks.regions:
        if region.mode in _FALLBACK:
            found = words(message["text"], region.von, region.bis)
            hits = _hits(region, found, index, params)
            if region.mode == SHORT and not hits:
                kinds["anfuehrung_kurz_ohne_treffer"] += 1
            parts += _matched(region, found, hits)
        else:
            parts.append(_part(region.von, region.bis, region.mode))
    return _merged(message["kennung"], parts)


def _source(message: Mapping, segments: Sequence[Mapping] | None):
    """Nachricht als Quelle; bei Abschnitten mit Klasse je Wort."""
    found = words(message["text"])
    norms = tuple(word.norm for word in found)
    if segments is None:
        return Source(message["kennung"], message["rolle"], norms)
    classes = []
    remaining = iter(segments)
    segment = next(remaining, None)
    for word in found:
        while segment is not None and segment["bis"] <= word.von:
            segment = next(remaining, None)
        classes.append(segment["klasse"])
    return Source(
        message["kennung"], message["rolle"], norms, tuple(classes)
    )


def _hits(
    region: Region, found: list[Word], index, params
) -> list[Hit]:
    """Ganze Wortfolge in Anführungen und Zitatmarken, sonst Ketten."""
    if region.mode != PLAIN:
        whole = index.whole(found, params["quote_min_words"])
        if whole is not None:
            return [whole]
    return index.chains(found, params["min_words"], params["gap_words"])


def _matched(
    region: Region, found: list[Word], hits: list[Hit]
) -> list:
    """Bereich in Treffer und Ersatz teilen. Deckt ein Treffer alle
    Wörter, gehört ihm der ganze Bereich samt Marken."""
    fallback = _FALLBACK[region.mode]
    if len(hits) == 1 and (hits[0].von, hits[0].bis) == (0, len(found)):
        return [_hit_part(region.von, region.bis, hits[0])]
    parts = []
    start = region.von
    for hit in hits:
        von, bis = found[hit.von].von, found[hit.bis - 1].bis
        if von > start:
            parts.append(_part(start, von, fallback))
        parts.append(_hit_part(von, bis, hit))
        start = bis
    if region.bis > start:
        parts.append(_part(start, region.bis, fallback))
    return parts


def _part(von: int, bis: int, klasse: str) -> dict:
    return {
        "von": von,
        "bis": bis,
        "klasse": klasse,
        "stufe": 1,
        "quelle": None,
    }


def _hit_part(von: int, bis: int, hit: Hit) -> dict:
    part = {
        "von": von,
        "bis": bis,
        "klasse": "fremdprosa",
        "stufe": 2,
        "quelle": hit.source.kennung,
    }
    if hit.source.rolle == FILE_ROLE:
        return part
    if hit.source.classes is None:
        if hit.source.rolle == "user":
            return part | {"klasse": "unklar"}
        return part
    found = {hit.source.classes[j] for j in hit.source_words}
    if found == {"eigen"}:
        return part | {"klasse": "eigen", "vermerk": SELF_QUOTE}
    return part | {
        "klasse": found.pop() if len(found) == 1 else "unklar"
    }


def _merged(kennung: str, parts: list[dict]) -> list[dict]:
    """Gleiche Nachbarn vereinen; Kennung der Nachricht voranstellen."""
    merged: list[dict] = []
    for part in parts:
        if merged and _same(merged[-1], part):
            merged[-1]["bis"] = part["bis"]
        else:
            merged.append({"nachricht": kennung} | part)
    return merged


def _same(left: Mapping, right: Mapping) -> bool:
    keys = ("klasse", "stufe", "quelle", "vermerk")
    return all(left.get(key) == right.get(key) for key in keys)


def _report(messages, segments, kinds, foreign: Foreign) -> dict:
    """Nur Zählungen: Nachrichten je Rolle, Abschnitte und Zeichen je
    Klasse und Stufe, Selbstzitate, Marken je Art, gelesene Sitzungen
    und Dateien, gehaltene Quellen, eigene Abschnitte ohne Treffer."""
    roles = Counter(message["rolle"] for message in messages)
    return {
        "nachrichten": {
            role: roles[role] for role in ("user", "assistant")
        },
        "klassen": {
            name: _tally(s for s in segments if s["klasse"] == name)
            for name in CLASSES
        },
        "stufen": {
            stage: _tally(
                s for s in segments if str(s["stufe"]) == stage
            )
            for stage in STAGES
        },
        "selbstzitate": _tally(s for s in segments if "vermerk" in s),
        "marken": {kind: kinds[kind] for kind in MARK_KINDS},
        "quellen": {
            "sitzungen": foreign.sessions,
            "dateien": foreign.files,
            "gehalten": len(foreign.sources),
        },
        "eigen_ohne_treffer": _tally(
            s
            for s in segments
            if (s["klasse"], s["stufe"]) == ("eigen", 1)
        ),
    }


def _tally(segments: Iterable[Mapping]) -> dict:
    lengths = [segment["bis"] - segment["von"] for segment in segments]
    return {"anzahl": len(lengths), "zeichen": sum(lengths)}
