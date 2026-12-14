"""Snapshots ablegen: Dateiname, Ergänzen, atomares Schreiben.

Format, Kopf und Lesen stehen in ``session_snapshot``.
"""

from __future__ import annotations

import glob
import os
import tempfile
from dataclasses import replace
from datetime import UTC
from pathlib import Path

from ki_dev.adapter.executors.session_transcript import (
    SessionTranscript,
    require_started_at,
)
from ki_dev.session_snapshot import (
    SnapshotError,
    read_snapshot,
    serialize_snapshot,
    title_slug,
)

_SID_CHARS = 8
_SUFFIX_LENGTHS = (8, 12, 16, 24, 32, 64)


def store_snapshot(
    transcript: SessionTranscript,
    title: str | None,
    directory: Path,
    part: int | None = None,
) -> Path:
    """Atomar ablegen; einen vorhandenen gleichen Stand ergänzen.

    Ein Stand ist (agent, session_id, source_digest). Liegt er schon
    vor, ergänzt ``_supplement`` dessen Datei. Sonst entsteht eine neue
    Datei; ``part`` nummeriert die Teile einer ID in mehreren
    Projektordnern, und bei Kollision wird das Digest-Suffix länger.
    """
    content = serialize_snapshot(transcript, title)
    base = snapshot_stem(transcript, title, part)
    matches = _same_state(transcript, base, directory)
    if len(matches) > 1:
        names = ", ".join(path.name for path in matches)
        raise SnapshotError(
            f"mehrere Dateien zum selben Stand: {names}; nicht ersetzt"
        )
    if matches:
        return _supplement(transcript, matches[0])
    for stem in _candidate_stems(base, transcript.source_digest):
        target = directory / f"{stem}.jsonl"
        if not target.exists() and _publish(target, content):
            return target
    raise SnapshotError(f"kein freier Snapshot-Name fuer {base}.jsonl")


def snapshot_stem(
    transcript: SessionTranscript,
    title: str | None,
    part: int | None = None,
) -> str:
    """UTC-Sitzungsbeginn, optionaler Titelslug/Anbieter, Kurz-ID und
    bei mehreren Teilen ``-teilN``."""
    started = require_started_at(transcript).astimezone(UTC)
    if not 2000 <= started.year <= 2099:
        raise SnapshotError(
            "Sitzungsbeginn ausserhalb 2000-2099; "
            "YY-Name nicht eindeutig"
        )
    sid8 = transcript.session_id[:_SID_CHARS]
    label = title_slug(title) if title is not None else transcript.agent
    suffix = f"-teil{part}" if part is not None else ""
    return f"{started:%y%m%dT%H}_{label}_{sid8}{suffix}"


def _same_state(
    transcript: SessionTranscript, base: str, directory: Path
) -> list[Path]:
    """Vorhandene Snapshots desselben Stands, unabhaengig vom Titel."""
    # base beginnt mit YYMMDDTHH; die ID kann selbst "_" enthalten.
    sid8 = transcript.session_id[:_SID_CHARS]
    pattern = f"{glob.escape(base[:9])}_*_{glob.escape(sid8)}*.jsonl"
    return [
        path
        for path in sorted(directory.glob(pattern))
        if _identity(read_snapshot(path).transcript)
        == _identity(transcript)
    ]


def _supplement(transcript: SessionTranscript, path: Path) -> Path:
    """Gespeicherten Stand um neue Metadaten ergänzen.

    Verweise ``bd:…#L`` nennen Dateizeilen; deshalb nur bei gleichen
    Nachrichtenzeilen. Dateiname, Titel, ``project`` und ``automatic``
    bleiben wie gespeichert, auch fehlende: sie sind nicht Inhalt (Teil
    2 bytegleicher Quellen findet ``…-teil1``). Neu kommen nur
    ``parser_version``, ``model_usage`` und ``diagnostics``.
    """
    stored = read_snapshot(path)
    if stored.transcript.messages != transcript.messages:
        raise SnapshotError(
            f"{path.name}: Nachrichtenzeilen weichen ab; nicht ersetzt"
        )
    supplemented = replace(
        stored.transcript,
        parser_version=transcript.parser_version,
        model_usage=transcript.model_usage,
        diagnostics=transcript.diagnostics,
    )
    unchanged = supplemented == stored.transcript
    if unchanged and stored.model_usage_recorded:
        return path
    _replace_file(path, serialize_snapshot(supplemented, stored.title))
    return path


def _identity(transcript: SessionTranscript) -> tuple[str, ...]:
    return (
        transcript.agent,
        transcript.session_id,
        transcript.source_digest,
    )


def _candidate_stems(base: str, digest: str) -> list[str]:
    return [base] + [f"{base}-{digest[:n]}" for n in _SUFFIX_LENGTHS]


def _publish(target: Path, content: bytes) -> bool:
    """Atomar und ohne Ueberschreiben; ``False`` nur, wenn der Name
    zwischenzeitlich belegt wurde. Fehler hinterlassen keine Datei."""
    tmp_name = _temporary(target.parent, content, mkdir=True)
    try:
        os.link(tmp_name, target)
    except FileExistsError:
        return False
    except OSError as exc:
        raise _unstorable(exc) from None
    finally:
        Path(tmp_name).unlink(missing_ok=True)
    return True


def _replace_file(target: Path, content: bytes) -> None:
    """Vorhandene Datei atomar ersetzen; scheitert das, bleibt sie
    unverändert und keine temporäre Datei zurück."""
    tmp_name = _temporary(target.parent, content, mkdir=False)
    try:
        os.replace(tmp_name, target)
    except OSError as exc:
        raise _unstorable(exc) from None
    finally:
        Path(tmp_name).unlink(missing_ok=True)


def _temporary(directory: Path, content: bytes, *, mkdir: bool) -> str:
    """Inhalt in eine temporäre Datei im Zielordner schreiben und
    sichern; bei Fehlern bleibt keine Datei zurück."""
    try:
        if mkdir:
            directory.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    except OSError as exc:
        raise _unstorable(exc) from None
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        Path(tmp_name).unlink(missing_ok=True)
        raise _unstorable(exc) from None
    return tmp_name


def _unstorable(exc: OSError) -> SnapshotError:
    return SnapshotError(
        f"Snapshot nicht ablegbar ({type(exc).__name__})"
    )
