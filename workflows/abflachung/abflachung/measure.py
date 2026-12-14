"""Trennungsmaß M1: Abschnitte eines Werkzeugs gegen das Gold (rein).

Gezählt werden Codepunkte ohne Leerraum (``str.isspace``), in Zähler
und Nenner. Das Werkzeug nennt eine Stelle eigen, wenn ihr Abschnitt
die Klasse ``eigen`` hat (auch mit Vermerk ``selbstzitat``);
``fremdprosa``, ``technik`` und ``unklar`` sind nicht eigen. Abstände
zählen in denselben Codepunkten.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from statistics import median

from .contract import SELF_QUOTE, ContractError
from .gold_template import FOREIGN, SELF
from .segments import check_coverage

OWN = "eigen"
UNCLEAR = "unklar"


@dataclass
class Tally:
    """Rohzählung einer Nachricht oder aller Nachrichten."""

    chars: int = 0
    foreign_runs: int = 0
    foreign_sentences: int = 0
    foreign_chars: int = 0
    own_chars: int = 0
    own_found: int = 0
    self_quotes: int = 0
    self_chars: int = 0
    self_found: int = 0
    unclear: int = 0
    distances: dict = field(
        default_factory=lambda: {FOREIGN: [], SELF: []}
    )
    unmatched: dict = field(
        default_factory=lambda: {FOREIGN: 0, SELF: 0}
    )

    def add(self, other: Tally) -> None:
        for name, value in vars(other).items():
            if isinstance(value, int):
                setattr(self, name, getattr(self, name) + value)
        for kind in (FOREIGN, SELF):
            self.distances[kind] += other.distances[kind]
            self.unmatched[kind] += other.unmatched[kind]


def measure(
    messages: Sequence[Mapping],
    gold: Sequence[Mapping],
    segments: Sequence[Mapping],
    params: Mapping,
    file: str,
) -> dict:
    """Bericht aus Bestand, Gold und Abschnitten; ``file`` nennt die
    Abschnittsdatei in Fehlern."""
    texts = {m["kennung"]: m["text"] for m in messages}
    by_message = _segments_by_message(segments, gold, file)
    total = Tally()
    per_message = {}
    for item in gold:
        kennung = item["kennung"]
        lines, own = zip(*by_message[kennung], strict=True)
        try:
            check_coverage(
                own, {"kennung": kennung, "text": texts[kennung]}
            )
        except ContractError:
            raise ContractError(
                f"{file}: Zeile {lines[0]}: Abschnitte von {kennung} "
                "überdecken die Nachricht nicht lückenlos"
            ) from None
        tally = _tally(
            texts[kennung], item, own, params["satz_woerter"]
        )
        per_message[kennung] = _numbers(tally)
        total.add(tally)
    return {
        "schwellen": {
            name: params[name]
            for name in (
                "satz_woerter",
                "fremd_als_eigen_max",
                "ausbeute_min",
            )
        },
        "gesamt": _numbers(total),
        "nachrichten": per_message,
        "ergebnis": _result(total, params),
    }


def _segments_by_message(segments, gold, file) -> dict[str, list]:
    """Abschnitte mit Zeilennummer je Kennung des Golds."""
    by_message: dict[str, list] = {item["kennung"]: [] for item in gold}
    for number, segment in enumerate(segments, start=1):
        if segment["nachricht"] not in by_message:
            raise ContractError(
                f"{file}: Zeile {number}: Nachricht außerhalb des Golds"
            )
        by_message[segment["nachricht"]].append((number, segment))
    for kennung, found in by_message.items():
        if not found:
            raise ContractError(
                f"{file}: Zeile {len(segments) + 1}: keine Abschnitte "
                f"für {kennung}"
            )
    return by_message


def _labels(text: str, item: Mapping, segments) -> tuple[list, list]:
    """Gold-Art und Werkzeug-Klasse (mit Vermerk) je Codepunkt."""
    gold = [OWN] * len(text)
    for kind in (FOREIGN, SELF):
        for von, bis in item[kind]:
            gold[von:bis] = [kind] * (bis - von)
    tool: list = [None] * len(text)
    for segment in segments:
        label = (segment["klasse"], segment.get("vermerk"))
        tool[segment["von"] : segment["bis"]] = [label] * (
            segment["bis"] - segment["von"]
        )
    return gold, tool


def _tally(text: str, item: Mapping, segments, sentence: int) -> Tally:
    gold, tool = _labels(text, item, segments)
    places = [i for i, char in enumerate(text) if not char.isspace()]
    g = [gold[i] for i in places]
    own = [tool[i][0] == OWN for i in places]
    tally = Tally(chars=len(places))
    for start, end in _runs(
        [
            kind == FOREIGN and is_own
            for kind, is_own in zip(g, own, strict=True)
        ]
    ):
        words = len(text[places[start] : places[end - 1] + 1].split())
        tally.foreign_runs += 1
        tally.foreign_sentences += words >= sentence
        tally.foreign_chars += end - start
    for kind, is_own in zip(g, own, strict=True):
        tally.own_chars += kind != FOREIGN
        tally.own_found += kind != FOREIGN and is_own
        tally.self_chars += kind == SELF
        tally.self_found += kind == SELF and is_own
    tally.self_quotes = len(_runs([kind == SELF for kind in g]))
    tally.unclear = sum(tool[i][0] == UNCLEAR for i in places)
    _distances(
        tally,
        FOREIGN,
        _edges([kind == FOREIGN for kind in g]),
        _edges([not is_own for is_own in own]),
    )
    _distances(
        tally,
        SELF,
        _edges([kind == SELF for kind in g]),
        _edges([tool[i][1] == SELF_QUOTE for i in places]),
    )
    return tally


def _runs(flags: list[bool]) -> list[tuple[int, int]]:
    """Maximal zusammenhängende Läufe wahrer Werte als
    (Anfang, Ende)."""
    runs = []
    for index, flag in enumerate(flags):
        if flag and (index == 0 or not flags[index - 1]):
            runs.append([index, index + 1])
        elif flag:
            runs[-1][1] = index + 1
    return [tuple(run) for run in runs]


def _edges(flags: list[bool]) -> list[int]:
    """Indizes, an denen ein Wert vom vorigen abweicht."""
    return [i for i in range(1, len(flags)) if flags[i] != flags[i - 1]]


def _distances(tally: Tally, kind: str, gold: list, tool: list) -> None:
    """Je Gold-Grenze den Abstand zur nächsten Werkzeug-Grenze; ohne
    Werkzeug-Grenze zählt sie als ohne Gegenstück."""
    if not tool:
        tally.unmatched[kind] += len(gold)
        return
    tally.distances[kind] += [
        min(abs(edge - other) for other in tool) for edge in gold
    ]


def _numbers(tally: Tally) -> dict:
    return {
        "zeichen": tally.chars,
        "fremd_als_eigen": {
            "anzahl": tally.foreign_sentences,
            "stellen": tally.foreign_runs,
            "zeichen": tally.foreign_chars,
        },
        "ausbeute": {
            "zeichen": tally.own_chars,
            "erkannt": tally.own_found,
            "anteil": _share(tally.own_found, tally.own_chars),
        },
        "selbstzitate": {
            "anzahl": tally.self_quotes,
            "zeichen": tally.self_chars,
            "erkannt": tally.self_found,
            "ausbeute": _share(tally.self_found, tally.self_chars),
        },
        "anteil_unklar": _share(tally.unclear, tally.chars),
        "grenzabstand": {
            kind: _boundaries(
                tally.distances[kind], tally.unmatched[kind]
            )
            for kind in (FOREIGN, SELF)
        },
    }


def _share(part: int, whole: int) -> float | None:
    return None if whole == 0 else part / whole


def _boundaries(distances: list[int], unmatched: int) -> dict:
    return {
        "grenzen": len(distances) + unmatched,
        "median": median(distances) if distances else None,
        "hoechstwert": max(distances) if distances else None,
        "ohne_gegenstueck": unmatched,
    }


def _result(total: Tally, params: Mapping) -> str:
    if total.own_chars == 0:
        return "nenner_null"
    passed = (
        total.foreign_sentences <= params["fremd_als_eigen_max"]
        and total.own_found / total.own_chars >= params["ausbeute_min"]
    )
    return "bestanden" if passed else "nicht_bestanden"
