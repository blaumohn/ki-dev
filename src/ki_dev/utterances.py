"""Äußerungen des Menschen aus abgelegten Sitzungs-Snapshots.

Gelesen werden die user-Nachrichten aller Snapshots eines Ordners
(Format von :mod:`ki_dev.session_snapshot`). Ausgesondert werden
ki-dev-Übergaben (``flow``) und eingefügte Absätze (``pasted``, siehe
:mod:`ki_dev.utterance_pasted`). Gleicher Text zählt einmal: Die
früheste Nachricht bleibt, die übrigen Kennungen stehen in
``also_in``. Die Zählung je Klasse erlaubt den Abgleich mit der
Rohsumme.

Kennung: ``<YYMMDDTHH>_<Sitzungskennung>#<position>``. Die
Sitzungskennung beginnt mit den ersten 8 Zeichen der Sitzungs-ID und
behält Zusätze des Dateinamens (Digest eines Abzweigs, ``-teilN``);
derselbe Stand unter mehreren Titeln ergibt dieselbe Kennung.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from functools import cache
from pathlib import Path

from ki_dev.flow.templates import SHIPPED
from ki_dev.session_filter import GENERATED_PROMPT
from ki_dev.session_snapshot import read_snapshot
from ki_dev.utterance_pasted import split_pasted, unwrap

SOURCE = "transcript"
FLOW = "flow"
PASTED = "pasted"
# Erste Zeilen der Übergabevorlagen, die eine Übergabe beginnen.
_HANDOFF_LABELS = ("Schritt:", "Empfänger:")
_SID_CHARS = 8
_TIME_PART = re.compile(r"[0-9]{6}T[0-9]{2}")


class UtteranceError(RuntimeError):
    """Ordner oder Snapshot ergibt keine eindeutigen Äußerungen.

    Meldungen nennen Datei und Kennung, nie Inhalte.
    """


@dataclass(frozen=True)
class Message:
    """Eine user-Nachricht mit Fundstelle, Text unverändert."""

    id: str
    session: str
    time: str | None
    file: str
    position: int
    text: str


@dataclass(frozen=True)
class Utterance:
    id: str
    session: str
    time: str | None
    file: str
    position: int
    source: str
    text: str
    also_in: tuple[str, ...]


@dataclass(frozen=True)
class Rejected:
    id: str
    reason: str
    text: str


@dataclass(frozen=True)
class Tally:
    count: int
    chars: int


@dataclass(frozen=True)
class Corpus:
    utterances: tuple[Utterance, ...]
    rejected: tuple[Rejected, ...]
    duplicates: Tally
    # Entfernte Hüllen <pasted_content …>: Nachrichten und Zeichen.
    wrappers: Tally
    raw: Tally

    def tallies(self) -> dict[str, Tally]:
        """Zahl und Zeichen je Klasse; ``raw`` ist die Rohsumme.

        Ohne die Platzhalter ``[…]`` ergeben die übrigen Klassen
        zusammen die Rohsumme."""
        return {
            "utterances": _tally(u.text for u in self.utterances),
            FLOW: self._rejected(FLOW),
            PASTED: self._rejected(PASTED),
            "duplicate": self.duplicates,
            "wrapper": self.wrappers,
            "raw": self.raw,
        }

    def _rejected(self, reason: str) -> Tally:
        return _tally(
            r.text for r in self.rejected if r.reason == reason
        )


def read_utterances(directory: Path) -> Corpus:
    """Alle Snapshots ``*.jsonl`` des Ordners lesen und aufteilen."""
    if not directory.is_dir():
        raise UtteranceError(f"{directory}: kein Ordner")
    messages = [
        message
        for path in sorted(directory.glob("*.jsonl"))
        for message in snapshot_messages(path)
    ]
    return build_corpus(messages)


def snapshot_messages(path: Path) -> list[Message]:
    """user-Nachrichten eines Snapshots mit Kennung."""
    transcript = read_snapshot(path).transcript
    prefix = _id_prefix(path, transcript.session_id)
    return [
        Message(
            id=f"{prefix}#{message.position}",
            session=transcript.session_id[:_SID_CHARS],
            time=message.timestamp,
            file=path.name,
            position=message.position,
            text=message.text,
        )
        for message in transcript.messages
        if message.role == "user"
    ]


def build_corpus(messages: Sequence[Message]) -> Corpus:
    """Übergaben aussondern, Doppelte zusammenfassen, eingefügte
    Absätze abtrennen."""
    flow: list[Message] = []
    own: list[Message] = []
    for message in messages:
        machine = is_machine(unwrap(message.text))
        (flow if machine else own).append(message)
    kept, duplicates = _deduplicate(own)
    utterances: list[Utterance] = []
    wrappers: list[int] = []
    rejected = [Rejected(m.id, FLOW, m.text) for m in flow]
    for message, also_in in kept:
        own_text = unwrap(message.text)
        if own_text != message.text:
            wrappers.append(len(message.text) - len(own_text))
        split = split_pasted(own_text)
        utterances.append(_utterance(message, split.text, also_in))
        rejected += [
            Rejected(message.id, PASTED, part) for part in split.pasted
        ]
    _require_unique(utterances)
    return Corpus(
        tuple(utterances),
        tuple(rejected),
        _tally(m.text for m in duplicates),
        Tally(len(wrappers), sum(wrappers)),
        _tally(m.text for m in messages),
    )


def is_machine(text: str) -> bool:
    """Beginnt der Text (nach Leerraum) wie eine ki-dev-Übergabe?"""
    start = text.lstrip()
    return start.startswith(machine_starts()) or bool(
        GENERATED_PROMPT.match(start)
    )


@cache
def machine_starts() -> tuple[str, ...]:
    """Anfänge aus den ersten Zeilen der mitgelieferten Vorlagen:
    Text vor dem ersten Platzhalter und vor einer Klammerangabe."""
    starts: set[str] = set()
    for folder in SHIPPED.joinpath("templates").iterdir():
        if not folder.is_dir():
            continue
        for resource in folder.iterdir():
            if not resource.name.endswith(".txt"):
                continue
            first = resource.read_text(encoding="utf-8").split("\n")[0]
            if first.startswith(_HANDOFF_LABELS):
                starts.add(_literal_start(first))
    return tuple(sorted(starts))


def to_jsonl(records: Iterable[Utterance | Rejected]) -> bytes:
    return "".join(
        json.dumps(asdict(record), ensure_ascii=False) + "\n"
        for record in records
    ).encode("utf-8")


def summary_line(corpus: Corpus) -> str:
    """Abschlusszeile: Zahl und Zeichen je Klasse und die Rohsumme."""
    return "; ".join(
        f"{name} {tally.count} ({tally.chars} Zeichen)"
        for name, tally in corpus.tallies().items()
    )


def _id_prefix(path: Path, session_id: str) -> str:
    """Zeitteil des Dateinamens und Sitzungskennung ab ``sid8``."""
    stem = path.stem
    time_part = stem[:9]
    found = stem.rfind(f"_{session_id[:_SID_CHARS]}")
    if not _TIME_PART.fullmatch(time_part) or found < len(time_part):
        raise UtteranceError(
            f"{path.name}: Dateiname passt nicht zum Schema "
            "YYMMDDTHH_name_sid8 der Sitzung"
        )
    return f"{time_part}_{stem[found + 1 :]}"


def _deduplicate(
    messages: Sequence[Message],
) -> tuple[list[tuple[Message, tuple[str, ...]]], list[Message]]:
    """Gleicher Text nach Leerraum-Normalisierung zählt einmal.

    Die früheste Nachricht (Zeitstempel, ohne Zeitstempel zuletzt,
    dann Kennung) bleibt; Reihenfolge der Ausgabe wie die Eingabe."""
    groups: dict[str, list[int]] = {}
    for index, message in enumerate(messages):
        key = " ".join(unwrap(message.text).split())
        groups.setdefault(key, []).append(index)
    also_in: dict[int, tuple[str, ...]] = {}
    duplicates: list[Message] = []
    for group in groups.values():
        earliest, *others = sorted(
            group, key=lambda index: _age(messages[index])
        )
        kept_id = messages[earliest].id
        also_in[earliest] = tuple(
            sorted({messages[i].id for i in others} - {kept_id})
        )
        duplicates += [messages[i] for i in others]
    kept = [
        (message, also_in[index])
        for index, message in enumerate(messages)
        if index in also_in
    ]
    return kept, duplicates


def _age(message: Message) -> tuple[bool, datetime | None, str]:
    if message.time is None:
        return (True, None, message.id)
    return (False, datetime.fromisoformat(message.time), message.id)


def _utterance(
    message: Message, text: str, also_in: tuple[str, ...]
) -> Utterance:
    return Utterance(
        id=message.id,
        session=message.session,
        time=message.time,
        file=message.file,
        position=message.position,
        source=SOURCE,
        text=text,
        also_in=also_in,
    )


def _require_unique(utterances: Sequence[Utterance]) -> None:
    seen: set[str] = set()
    for utterance in utterances:
        if utterance.id in seen:
            raise UtteranceError(
                f"Kennung {utterance.id} mit abweichendem Text in "
                "mehreren Snapshots"
            )
        seen.add(utterance.id)


def _literal_start(first_line: str) -> str:
    return first_line.split("${")[0].split(" (")[0].rstrip()


def _tally(texts: Iterable[str]) -> Tally:
    lengths = [len(text) for text in texts]
    return Tally(len(lengths), sum(lengths))
