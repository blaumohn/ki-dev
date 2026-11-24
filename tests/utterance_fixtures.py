"""Erfundene kleine Snapshots für die Äußerungstests."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from ki_dev.adapter.executors.session_transcript import (
    SessionTranscript,
    TranscriptMessage,
)
from ki_dev.session_snapshot import serialize_snapshot

START = "2026-11-01T10:00:00+00:00"
DIGEST = "a" * 64


def write_snapshot(
    directory: Path,
    name: str,
    session_id: str,
    user_texts: list[str],
    start: str = START,
    parser_version: str = "t1",
    automatic: bool | None = None,
) -> Path:
    """Snapshot ``name`` mit je einer Antwort nach jeder user-Nachricht;
    Zeitstempel minütlich ab ``start``."""
    begin = datetime.fromisoformat(start)
    texts = [
        text
        for user_text in user_texts
        for text in (("user", user_text), ("assistant", "ok"))
    ]
    messages = tuple(
        TranscriptMessage(
            ordinal=None,
            role=role,
            text=text,
            source_line=index,
            position=index,
            timestamp=(begin + timedelta(minutes=index)).isoformat(),
        )
        for index, (role, text) in enumerate(texts, start=1)
    )
    transcript = SessionTranscript(
        agent="claude",
        session_id=session_id,
        source_digest=DIGEST,
        parser_version=parser_version,
        started_at=begin.isoformat(),
        last_activity_at=messages[-1].timestamp,
        messages=messages,
        diagnostics={},
        automatic=automatic,
    )
    path = directory / name
    path.write_bytes(serialize_snapshot(transcript, None))
    return path
