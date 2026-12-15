"""Stufe 2: Textabgleich gegen ältere Nachrichten derselben und
anderer Sitzungen.

Wörter sind ``\\w+`` in Kleinschreibung (casefold) mit ihrem
Zeichenbereich im Original; Leerraum, Umbrüche und Markdown zählen
nicht. Der Index enthält Wortfolgen der Länge ``shingle_words`` aller
bisher hinzugefügten Nachrichten; Quellen stehen in der Reihenfolge,
in der sie hinzukommen, also nach Alter. Ein Treffer nennt den
Quellbereich seiner Ketten, damit die Klasse der Quellstelle bestimmbar
bleibt. Die Quellart nennt allein ``Source.rolle``.

Fremde Quellen hält :class:`Prefilter` nur, wenn sie eine Wortfolge
der Länge ``shingle_words`` der Menschnachrichten oder eine kürzere
Anführung daraus am Stück enthalten (ki-dev-ablauf-urq.19.2).
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime

_WORD = re.compile(r"\w+")


@dataclass(frozen=True)
class Word:
    norm: str
    von: int
    bis: int


@dataclass(frozen=True)
class Source:
    """Ältere Nachricht; ``classes`` je Wort nur bei Menschnachrichten,
    deren Abschnitte schon bestimmt sind."""

    kennung: str
    rolle: str
    words: tuple[str, ...]
    classes: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Dated:
    """Nachricht einer anderen Sitzung oder Zeilen einer Datei mit
    zeitzonenbehafteter Zeit."""

    zeit: datetime
    source: Source


@dataclass(frozen=True)
class Foreign:
    """Gehaltene fremde Quellen, nach Zeit sortiert, und die Zahl
    gelesener fremder Sitzungen und Dateien."""

    sessions: int
    files: int
    sources: tuple[Dated, ...]


@dataclass(frozen=True)
class Hit:
    """Treffer über die Wörter ``[von, bis)`` des Bereichs und die
    Wörter ``source_words`` der Quelle."""

    von: int
    bis: int
    source: Source
    source_words: tuple[int, ...]


def words(
    text: str, start: int = 0, end: int | None = None
) -> list[Word]:
    end = len(text) if end is None else end
    return [
        Word(match[0].casefold(), match.start(), match.end())
        for match in _WORD.finditer(text, start, end)
    ]


class SourceIndex:
    """Ältere Nachrichten als Quellen des Abgleichs."""

    def __init__(self, shingle_words: int) -> None:
        self.shingle_words = shingle_words
        self.sources: list[Source] = []
        self._shingles: dict[tuple[str, ...], list[tuple[int, int]]] = (
            defaultdict(list)
        )

    def add(self, source: Source) -> None:
        number = len(self.sources)
        self.sources.append(source)
        shingles = _shingles(source.words, self.shingle_words)
        for j, key in enumerate(shingles):
            self._shingles[key].append((number, j))

    def chains(
        self, found: list[Word], min_words: int, gap_words: int
    ) -> list[Hit]:
        """Treffer ab ``min_words`` Wörtern; ein Wort gehört zur
        ältesten Quelle, deren Kette es überdeckt, Lückenwörter
        eingeschlossen."""
        per_source: dict[int, list[tuple[int, int]]] = defaultdict(list)
        k = self.shingle_words
        norms = [word.norm for word in found]
        for i in range(len(norms) - k + 1):
            for number, j in self._shingles.get(
                tuple(norms[i : i + k]), ()
            ):
                per_source[number].append((i, j))
        # Je Wort der Nachricht: (Quelle, Quellbereich seiner Kette).
        owner: list[tuple[int, range] | None] = [None] * len(found)
        for number in sorted(per_source):
            for von, bis, span in _merge(
                per_source[number], k, gap_words
            ):
                if bis - von < min_words:
                    continue
                for i in range(von, bis):
                    if owner[i] is None:
                        owner[i] = (number, span)
        return _runs(owner, self.sources)

    def whole(
        self, found: list[Word], quote_min_words: int
    ) -> Hit | None:
        """Älteste Quelle, die die ganze Wortfolge am Stück enthält;
        das erste und das letzte Wort dürfen abgeschnitten sein."""
        if not found or len(found) < quote_min_words:
            return None
        norms = [word.norm for word in found]
        for source in self.sources:
            j = _find(source.words, norms)
            if j is not None:
                span = tuple(range(j, j + len(norms)))
                return Hit(0, len(found), source, span)
        return None


class Prefilter:
    """Entscheidet, ob eine fremde Quelle in den Speicher kommt."""

    def __init__(
        self,
        shingle_words: int,
        texts: Iterable[Sequence[str]],
        quotes: Iterable[Sequence[str]],
    ) -> None:
        self.shingle_words = shingle_words
        self._shingles = {
            key
            for norms in texts
            for key in _shingles(norms, shingle_words)
        }
        self._quotes = [list(quote) for quote in quotes]

    def keeps(self, norms: tuple[str, ...]) -> bool:
        """Eine gemeinsame Wortfolge oder eine kurze Anführung am Stück,
        mit denselben Randregeln wie :meth:`SourceIndex.whole`."""
        return any(
            key in self._shingles
            for key in _shingles(norms, self.shingle_words)
        ) or any(
            _find(norms, quote) is not None for quote in self._quotes
        )


def _shingles(
    norms: Sequence[str], k: int
) -> Iterator[tuple[str, ...]]:
    """Wortfolgen der Länge ``k`` in Reihenfolge ihres Anfangs."""
    for j in range(len(norms) - k + 1):
        yield tuple(norms[j : j + k])


def _merge(
    hits: list[tuple[int, int]], k: int, gap_words: int
) -> list[tuple[int, int, range]]:
    """Treffer einer Quelle zu Ketten vereinen: Lücke in der Nachricht
    höchstens ``gap_words``, Reihenfolge in der Quelle gleich. Liefert
    Wortbereich jeder Kette und ihren Quellbereich vom ersten bis zum
    letzten getroffenen Wort der Quelle."""
    # Kette: [von, bis, Treffer (i, j)]
    chains: list[list] = []
    for i, j in sorted(hits):
        best = None
        for chain in chains:
            last_i, last_j = chain[2][-1]
            if last_i < i <= chain[1] + gap_words and j > last_j:
                skew = abs((j - last_j) - (i - last_i))
                if best is None or skew < best[0]:
                    best = (skew, chain)
        if best is None:
            chains.append([i, i + k, [(i, j)]])
            continue
        chain = best[1]
        chain[1] = max(chain[1], i + k)
        chain[2].append((i, j))
    return [
        (von, bis, range(found[0][1], found[-1][1] + k))
        for von, bis, found in chains
    ]


def _runs(
    owner: list[tuple[int, range] | None], sources: list[Source]
) -> list[Hit]:
    """Aufeinanderfolgende Wörter derselben Quelle zu Treffern; der
    Quellbereich vereint die Quellbereiche ihrer Ketten."""
    hits: list[Hit] = []
    start = 0
    for i in range(1, len(owner) + 1):
        if i < len(owner) and _number(owner[i]) == _number(
            owner[start]
        ):
            continue
        if owner[start] is not None:
            spans = {owner[t][1] for t in range(start, i)}
            span = tuple(sorted({j for chain in spans for j in chain}))
            hits.append(Hit(start, i, sources[owner[start][0]], span))
        start = i
    return hits


def _number(owned: tuple[int, range] | None) -> int | None:
    return None if owned is None else owned[0]


def _find(source: tuple[str, ...], quote: list[str]) -> int | None:
    m = len(quote)
    for j in range(len(source) - m + 1):
        if all(
            _fits(index, m, word, source[j + index])
            for index, word in enumerate(quote)
        ):
            return j
    return None


def _fits(index: int, m: int, word: str, candidate: str) -> bool:
    """Randwörter dürfen abgeschnitten sein: das erste vorn, das
    letzte hinten, ein einzelnes auf beiden Seiten."""
    first, last = index == 0, index == m - 1
    if first and last:
        return word in candidate
    if first:
        return candidate.endswith(word)
    if last:
        return candidate.startswith(word)
    return word == candidate
