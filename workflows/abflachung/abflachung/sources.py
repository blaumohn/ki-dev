"""Ein- und Ausgabe der Quellen: Bestand einer Sitzung, fremde Quellen
aus den Globs ``sitzungen`` (ki-dev-ablauf-urq.19.2) und ``dateien``
(ki-dev-ablauf-urq.19.3).

Kennungen haben die Form ``Präfix#position``. Fremd ist ein Snapshot,
dessen ``session_id[:8]`` keinem sid8 einer Bestandskennung gleicht
(8 Zeichen nach dem ersten ``_``); Snapshots derselben Sitzung
entfallen. Jede Nachricht eines fremden Snapshots braucht eine Zeit.

Dateien liest ``git blame --line-porcelain`` im Ordner der Datei.
Zeilen desselben Commits am Stück bilden eine Quelle der Rolle
``datei`` mit dessen committer-time; ihre Kennung ist der Verweis
``Pfad#L<von>-L<bis>``, der Pfad relativ zu workdir in POSIX-Form.

Gehalten wird eine Quelle nur, wenn ``keeps`` ihre Wörter annimmt,
schon beim Lesen: Der Speicher wächst mit der Sitzung, nicht mit dem
Archiv. ``Foreign`` zählt die gelesenen fremden Sitzungen und Dateien.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path

from plumbum import CommandNotFound, local
from plumbum.commands.processes import (
    ProcessExecutionError,
    ProcessTimedOut,
)

from ki_dev.session_snapshot import SnapshotError, read_snapshot
from ki_dev.utterances import UtteranceError, id_prefix

from .contract import FILE_ROLE, ContractError, aware_time
from .matching import Dated, Foreign, Source, words

_SID_CHARS = 8

Keeps = Callable[[tuple[str, ...]], bool]


def snapshot_records(path: Path) -> list[dict]:
    """Nachrichten des Snapshots als Zeilen des Bestands."""
    return _read(path)[1]


def foreign_sources(
    workdir: Path,
    params: Mapping,
    messages: Iterable[Mapping],
    keeps: Keeps,
) -> Foreign:
    """Gehaltene Nachrichten anderer Sitzungen und Dateizeilen, nach
    Zeit sortiert."""
    sessions, kept = _session_sources(
        workdir, params["sitzungen"], messages, keeps
    )
    files = _paths(workdir, params["dateien"], "dateien", "keine Datei")
    for path in files:
        kept += _file_sources(
            workdir, path, params["blame_timeout_s"], keeps
        )
    kept.sort(key=lambda dated: dated.zeit)
    return Foreign(sessions, len(files), tuple(kept))


def _session_sources(
    workdir: Path,
    patterns: Iterable[str],
    messages: Iterable[Mapping],
    keeps: Keeps,
) -> tuple[int, list[Dated]]:
    """Zahl fremder Sitzungen und ihre gehaltenen Nachrichten."""
    own = {_sid8(message["kennung"]) for message in messages}
    sessions: set[str] = set()
    kept: list[Dated] = []
    for path in _paths(workdir, patterns, "sitzungen", "kein Snapshot"):
        session_id, records = _read(path)
        if session_id[:_SID_CHARS] in own:
            continue
        sessions.add(session_id)
        kept += _kept(records, keeps)
    return len(sessions), kept


def _paths(
    workdir: Path, patterns: Iterable[str], field: str, missing: str
) -> list[Path]:
    """Dateien aller Globs relativ zu ``workdir``, jede einmal; ein Glob
    ohne Treffer ist ein Fehler mit seinem Feldpfad."""
    found: set[Path] = set()
    for number, pattern in enumerate(patterns):
        paths = {
            Path(os.path.normpath(p))
            for p in workdir.glob(pattern)
            if p.is_file()
        }
        if not paths:
            raise ContractError(
                f"params.segments.{field}.{number}: {missing}"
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


def _kept(records: Iterable[Mapping], keeps: Keeps) -> Iterator[Dated]:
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


def _file_sources(
    workdir: Path, path: Path, timeout: int, keeps: Keeps
) -> Iterator[Dated]:
    """Zeilen desselben Commits am Stück als gehaltene Quellen."""
    name = Path(os.path.relpath(path, workdir)).as_posix()
    output = _blame(path, name, timeout)
    for von, bis, zeit, text in _commit_runs(_blame_lines(output)):
        norms = tuple(word.norm for word in words(text))
        if keeps(norms):
            yield Dated(
                datetime.fromtimestamp(zeit, UTC),
                Source(f"{name}#L{von}-L{bis}", FILE_ROLE, norms),
            )


def _commit_runs(
    lines: Iterable[tuple[str, int, str]],
) -> Iterator[tuple[int, int, int, str]]:
    """Erste und letzte Zeilennummer (ab 1), committer-time und Text
    jeder Folge von Zeilen desselben Commits."""
    numbered = enumerate(lines, start=1)
    for (_, zeit), run in groupby(numbered, key=lambda n: n[1][:2]):
        run = list(run)
        text = "\n".join(line[2] for _, line in run)
        yield run[0][0], run[-1][0], zeit, text


def _blame(path: Path, name: str, timeout: int) -> str:
    """Ausgabe von ``git blame --line-porcelain``; Fehler nennen die
    Datei ``name``, nie die Prozessausgabe."""
    arguments = ["blame", "--line-porcelain", "--", path.name]
    try:
        git = local["git"].with_cwd(path.parent)
        _, stdout, _ = git.run(arguments, retcode=0, timeout=timeout)
    except CommandNotFound:
        raise ContractError(f"{name}: git nicht startbar") from None
    except ProcessTimedOut:
        raise ContractError(
            f"{name}: git blame nach {timeout} s abgebrochen"
        ) from None
    except ProcessExecutionError as exc:
        raise ContractError(
            f"{name}: git blame endet mit Exit {exc.retcode}"
        ) from None
    return stdout


def _blame_lines(output: str) -> Iterator[tuple[str, int, str]]:
    """Commit, committer-time und Inhalt jeder Zeile in Reihenfolge.
    Jede Zeile beginnt mit einem Kopf ``<commit> ...`` und endet mit
    ihrem Inhalt nach einem Tabulator."""
    commit, zeit, header = "", 0, True
    for line in output.removesuffix("\n").split("\n") if output else ():
        if header:
            commit, header = line.split(" ", 1)[0], False
        elif line.startswith("\t"):
            yield commit, zeit, line[1:]
            header = True
        elif line.startswith("committer-time "):
            zeit = int(line.split(" ", 1)[1])
