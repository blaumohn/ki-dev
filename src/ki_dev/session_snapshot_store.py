"""Snapshots ablegen: Dateiname, Wiederverwendung, atomares Schreiben.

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
    """Atomar ablegen; identische Stände wiederverwenden.

    ``part`` nummeriert die Teile einer ID in mehreren Projektordnern.
    Neue Stände erhalten ein bei Kollision verlängertes Digest-Suffix.
    """
    content = serialize_snapshot(transcript, title)
    base = snapshot_stem(transcript, title, part)
    existing = _same_identity(transcript, base, directory)
    if existing is not None:
        return existing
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


def _same_identity(
    transcript: SessionTranscript, base: str, directory: Path
) -> Path | None:
    """Vorhandener Snapshot derselben Identitaet, unabhaengig vom Titel.

    Gleiche Identitaet mit abweichendem Inhalt ist ein Fehler;
    Projektordner und Startart gehoeren nicht zum Inhalt (byte-gleiche
    Quellen in zwei Ordnern, Snapshots ohne ``project``/``automatic``).
    """
    # base beginnt mit YYMMDDTHH; die ID kann selbst "_" enthalten.
    sid8 = transcript.session_id[:_SID_CHARS]
    pattern = f"{glob.escape(base[:9])}_*_{glob.escape(sid8)}*.jsonl"
    for path in sorted(directory.glob(pattern)):
        stored = read_snapshot(path).transcript
        if _identity(stored) != _identity(transcript):
            continue
        aligned = replace(
            stored,
            project=transcript.project,
            automatic=transcript.automatic,
        )
        if aligned != transcript:
            raise SnapshotError(
                f"{path.name}: abweichender Inhalt bei identischem "
                "Schluessel (agent, session_id, source_digest, "
                "parser_version)"
            )
        return path
    return None


def _identity(transcript: SessionTranscript) -> tuple[str, ...]:
    return (
        transcript.agent,
        transcript.session_id,
        transcript.source_digest,
        transcript.parser_version,
    )


def _candidate_stems(base: str, digest: str) -> list[str]:
    return [base] + [f"{base}-{digest[:n]}" for n in _SUFFIX_LENGTHS]


def _publish(target: Path, content: bytes) -> bool:
    """Atomar und ohne Ueberschreiben; ``False`` nur, wenn der Name
    zwischenzeitlich belegt wurde. Fehler hinterlassen keine Datei."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=target.parent, prefix=".tmp-"
        )
    except OSError as exc:
        raise SnapshotError(
            f"Snapshot nicht ablegbar ({type(exc).__name__})"
        ) from None
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(tmp_name, target)
    except FileExistsError:
        return False
    except OSError as exc:
        raise SnapshotError(
            f"Snapshot nicht ablegbar ({type(exc).__name__})"
        ) from None
    finally:
        Path(tmp_name).unlink(missing_ok=True)
    return True
