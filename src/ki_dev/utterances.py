"""Äußerungen des Menschen aus abgelegten Sitzungs-Snapshots.

Gelesen werden die user-Nachrichten aller Snapshots eines Ordners
(Format von :mod:`ki_dev.session_snapshot`). Nach der Überholung
(``superseded``, über alle Dateien) ausgesondert werden zuerst
Nachrichten automatisch gestarteter Sitzungen (``automatic``,
Kopffeld des Snapshots), danach ki-dev-Übergaben (``flow``) und
eingefügte Absätze (``pasted``, siehe
:mod:`ki_dev.utterance_pasted`). Gleicher Text zählt einmal: Die
früheste Nachricht bleibt, die übrigen Kennungen stehen in
``also_in``. Bleibt nach Hülle und eingefügten Absätzen nur Leerraum
und Platzhalter, ist die Nachricht ``empty``. Ein Snapshot, dessen
Transkript den Vertrag verletzt, geht als ``unreadable`` nach
``rejected``; der Lauf geht weiter. Kollidiert eine Kennung mit
abweichendem Text zwischen zwei Parser-Versionen derselben Art
(``claude-dialog-1``/``-2``), gilt die ganze Datei mit der höheren
Nummer, die andere zählt als ``superseded``. Die Zählung je Klasse
erlaubt den Abgleich mit der Rohsumme.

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
from ki_dev.session_snapshot import SnapshotContractError, read_snapshot
from ki_dev.utterance_pasted import MARKER, split_pasted, unwrap

SOURCE = "transcript"
FLOW = "flow"
PASTED = "pasted"
AUTOMATIC = "automatic"
UNREADABLE = "unreadable"
# Erste Zeilen der Übergabevorlagen, die eine Übergabe beginnen.
_HANDOFF_LABELS = ("Schritt:", "Empfänger:")
_SID_CHARS = 8
_TIME_PART = re.compile(r"[0-9]{6}T[0-9]{2}")
_PARSER_VERSION = re.compile(r"(?P<kind>.+)-(?P<number>[0-9]+)")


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
    parser_version: str
    automatic: bool = False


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
    empty: Tally
    superseded: Tally
    raw: Tally

    def tallies(self) -> dict[str, Tally]:
        """Zahl und Zeichen je Klasse; ``raw`` ist die Rohsumme.

        Ohne die Platzhalter ``[…]`` ergeben die übrigen Klassen
        zusammen die Rohsumme. ``unreadable`` (Dateien) steht
        außerhalb davon, siehe :meth:`unreadable`."""
        return {
            "utterances": _tally(u.text for u in self.utterances),
            AUTOMATIC: self._rejected(AUTOMATIC),
            FLOW: self._rejected(FLOW),
            PASTED: self._rejected(PASTED),
            "duplicate": self.duplicates,
            "wrapper": self.wrappers,
            "empty": self.empty,
            "superseded": self.superseded,
            "raw": self.raw,
        }

    def unreadable(self) -> Tally:
        """Snapshots mit verletztem Vertrag: Dateien und Zeichen der
        Meldungen, nicht der Nachrichten."""
        return self._rejected(UNREADABLE)

    def _rejected(self, reason: str) -> Tally:
        return _tally(
            r.text for r in self.rejected if r.reason == reason
        )


def read_utterances(directory: Path) -> Corpus:
    """Alle Snapshots ``*.jsonl`` des Ordners lesen und aufteilen."""
    if not directory.is_dir():
        raise UtteranceError(f"{directory}: kein Ordner")
    try:
        paths = sorted(directory.glob("*.jsonl"))
    except OSError as exc:
        raise UtteranceError(
            f"{directory}: nicht lesbar ({type(exc).__name__})"
        ) from None
    messages: list[Message] = []
    unreadable: list[Rejected] = []
    for path in paths:
        try:
            messages += snapshot_messages(path)
        except SnapshotContractError as exc:
            unreadable.append(Rejected(path.name, UNREADABLE, str(exc)))
    return build_corpus(messages, unreadable)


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
            parser_version=transcript.parser_version,
            automatic=transcript.automatic is True,
        )
        for message in transcript.messages
        if message.role == "user"
    ]


def build_corpus(
    messages: Sequence[Message], unreadable: Sequence[Rejected] = ()
) -> Corpus:
    """Automatische, Übergaben, leere und überholte Nachrichten
    aussondern, Doppelte zusammenfassen, Eingefügtes abtrennen."""
    # Überholung über alle Dateien, damit ein älterer Stand auch von
    # einem automatischen neueren überholt wird.
    current, superseded = _drop_superseded(messages)
    automatic = [m for m in current if m.automatic]
    flow: list[Message] = []
    own: list[Message] = []
    for message in (m for m in current if not m.automatic):
        machine = is_machine(unwrap(message.text))
        (flow if machine else own).append(message)
    kept, duplicates = _deduplicate(own)
    utterances: list[Utterance] = []
    wrappers: list[int] = []
    empty: list[str] = []
    rejected = [Rejected(m.id, AUTOMATIC, m.text) for m in automatic]
    rejected += [Rejected(m.id, FLOW, m.text) for m in flow]
    for message, also_in in kept:
        own_text = unwrap(message.text)
        if own_text != message.text:
            wrappers.append(len(message.text) - len(own_text))
        split = split_pasted(own_text)
        if _is_empty(split.text):
            empty.append(split.text)
        else:
            utterances.append(_utterance(message, split.text, also_in))
        rejected += [
            Rejected(message.id, PASTED, part) for part in split.pasted
        ]
    _require_unique(utterances)
    return Corpus(
        tuple(utterances),
        tuple(rejected) + tuple(unreadable),
        _tally(m.text for m in duplicates),
        Tally(len(wrappers), sum(wrappers)),
        _tally(empty),
        _tally(m.text for m in superseded),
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
    line = "; ".join(
        f"{name} {tally.count} ({tally.chars} Zeichen)"
        for name, tally in corpus.tallies().items()
    )
    return f"{line}; unreadable {corpus.unreadable().count} Dateien"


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
    try:
        return (False, datetime.fromisoformat(message.time), message.id)
    except ValueError:
        raise UtteranceError(
            f"{message.file}: Zeitstempel von {message.id} ungültig"
        ) from None


def _is_empty(text: str) -> bool:
    """Nur Leerraum und Platzhalter."""
    return not text.replace(MARKER, "").strip()


def _drop_superseded(
    messages: Sequence[Message],
) -> tuple[list[Message], list[Message]]:
    """Nachrichten der Dateien trennen, die eine Datei derselben
    Sitzung mit höherer Parser-Nummer überholt: gleiche Kennung,
    abweichender Text, gleiche Parser-Art, verschiedene Nummern."""
    by_id: dict[str, list[Message]] = {}
    for message in messages:
        if not is_machine(unwrap(message.text)):
            by_id.setdefault(message.id, []).append(message)
    losers: set[str] = set()
    for group in by_id.values():
        texts = {" ".join(unwrap(m.text).split()) for m in group}
        if len(texts) > 1:
            losers |= _older_files(group)
    return (
        [m for m in messages if m.file not in losers],
        [m for m in messages if m.file in losers],
    )


def _older_files(group: Sequence[Message]) -> set[str]:
    """Dateien ohne die höchste Parser-Nummer; leer, wenn die Arten
    verschieden oder die Nummern nicht eindeutig sind."""
    numbered: dict[str, tuple[str, int]] = {}
    for message in group:
        match = _PARSER_VERSION.fullmatch(message.parser_version)
        if match is None:
            return set()
        numbered[message.file] = (match["kind"], int(match["number"]))
    kinds = {kind for kind, _ in numbered.values()}
    numbers = [number for _, number in numbered.values()]
    if len(kinds) != 1 or len(set(numbers)) != len(numbers):
        return set()
    top = max(numbers)
    return {f for f, (_, number) in numbered.items() if number != top}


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
