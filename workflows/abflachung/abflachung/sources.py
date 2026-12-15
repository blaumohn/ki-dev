"""Ein- und Ausgabe der Snapshots: Bestand einer Sitzung und fremde
Quellen aus den Globs ``sitzungen`` (ki-dev-ablauf-urq.19.2).

Kennungen haben die Form ``Präfix#position``. Fremd ist ein Snapshot,
dessen ``session_id[:8]`` keinem sid8 einer Bestandskennung gleicht
(8 Zeichen nach dem ersten ``_``); Snapshots derselben Sitzung
entfallen. Jede Nachricht eines fremden Snapshots braucht eine Zeit.
Gehalten wird sie nur, wenn ``keeps`` ihre Wörter annimmt, schon beim
Lesen: Der Speicher wächst mit der Sitzung, nicht mit dem Archiv.
``Foreign.sessions`` zählt die gelesenen fremden Sitzungen.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path

from ki_dev.session_snapshot import SnapshotError, read_snapshot
from ki_dev.utterances import UtteranceError, id_prefix

from .contract import ContractError, aware_time
from .matching import Dated, Foreign, Source, words

_SID_CHARS = 8


def snapshot_records(path: Path) -> list[dict]:
    """Nachrichten des Snapshots als Zeilen des Bestands."""
    return _read(path)[1]


def foreign_sources(
    workdir: Path,
    patterns: Iterable[str],
    messages: Iterable[Mapping],
    keeps: Callable[[tuple[str, ...]], bool],
) -> Foreign:
    """Gehaltene Nachrichten anderer Sitzungen, nach Zeit sortiert."""
    own = {_sid8(message["kennung"]) for message in messages}
    sessions: set[str] = set()
    kept: list[Dated] = []
    for path in _snapshot_paths(workdir, patterns):
        session_id, records = _read(path)
        if session_id[:_SID_CHARS] in own:
            continue
        sessions.add(session_id)
        kept += _kept(records, keeps)
    kept.sort(key=lambda dated: dated.zeit)
    return Foreign(len(sessions), tuple(kept))


def _snapshot_paths(
    workdir: Path, patterns: Iterable[str]
) -> list[Path]:
    """Dateien aller Globs relativ zu ``workdir``, jede einmal; ein Glob
    ohne Treffer ist ein Fehler mit seinem Feldpfad."""
    found: set[Path] = set()
    for number, pattern in enumerate(patterns):
        paths = {p for p in workdir.glob(pattern) if p.is_file()}
        if not paths:
            raise ContractError(
                f"params.segments.sitzungen.{number}: kein Snapshot"
            )
        found |= paths
    return sorted(found)


def _read(path: Path) -> tuple[str, list[dict]]:
    """Sitzungskennung und Nachrichten des Snapshots."""
    try:
        transcript = read_snapshot(path).transcript
        prefix = id_prefix(path, transcript.session_id)
    except (SnapshotError, UtteranceError) as exc:
        raise ContractError(
            f"{path.name}: {type(exc).__name__}"
        ) from None
    return transcript.session_id, [
        {
            "kennung": f"{prefix}#{message.position}",
            "rolle": message.role,
            "position": message.position,
            "zeit": message.timestamp,
            "text": message.text,
        }
        for message in transcript.messages
    ]


def _kept(
    records: Iterable[Mapping], keeps: Callable[[tuple[str, ...]], bool]
) -> Iterator[Dated]:
    """Zeit jeder Nachricht prüfen, nur angenommene halten."""
    for record in records:
        zeit = aware_time(record)
        norms = tuple(word.norm for word in words(record["text"]))
        if keeps(norms):
            yield Dated(
                zeit, Source(record["kennung"], record["rolle"], norms)
            )


def _sid8(kennung: str) -> str:
    return kennung.split("_", 1)[1][:_SID_CHARS]
