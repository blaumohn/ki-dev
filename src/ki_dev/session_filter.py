"""Auswahlregeln für automatische Sitzungen außerhalb der Adapter.

Automatisch ist eine Sitzung, die nicht-interaktiv gestartet wurde und
keine menschliche Eingabe enthält: ``codex exec`` sowie Claude mit
``--print``, solange kein Mensch in der Sitzung eingegeben hat.
Dieselbe Regel setzt die Startart (``automatic``) jedes Transkripts,
das aus einer Rohquelle als Snapshot oder JSONL ausgegeben wird.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from fnmatch import fnmatchcase
from pathlib import Path

from ki_dev.adapter.executors.session_catalog import (
    SessionRef,
    session_sources,
)
from ki_dev.adapter.executors.session_config import read_session_config
from ki_dev.adapter.executors.session_metadata import (
    read_session_header,
)
from ki_dev.adapter.executors.session_transcript import (
    SessionTranscript,
    TranscriptError,
)

_DEFAULT_EXCLUDES = (
    "*/pytest-of-*/*",
    "*/readme-check/*",
    "*/readme-walkthrough/*",
)
# Für Sitzungen ohne Herkunftsmerkmal (ältere Läufe, Codex ohne exec).
GENERATED_PROMPT = re.compile(
    r"^(?:Bauauftrag fuer Lauf|Unabhaengiger Review fuer Lauf) "
    r"[^\n]+, Runde [0-9]+\.\nArbeitsverzeichnis:"
)


def is_automatic_session(
    agent: str, path: Path, exclude_cwd: Sequence[str]
) -> bool:
    header = read_session_header(agent, path)
    if header.subagent or header.codex_exec:
        return True
    if header.cwd is not None and any(
        fnmatchcase(header.cwd, pattern)
        for pattern in (*_DEFAULT_EXCLUDES, *exclude_cwd)
    ):
        return True
    if header.claude_sdk_input and not header.later_human_input:
        return True
    return (
        header.first_user_text is not None
        and GENERATED_PROMPT.match(header.first_user_text) is not None
    )


def configured_exclude_cwd() -> tuple[str, ...]:
    """``exclude_cwd`` der Sitzungskonfiguration; ungültige
    Konfiguration ist ein ``TranscriptError`` wie bei den Lesern."""
    try:
        config = read_session_config()
    except ValueError as exc:
        raise TranscriptError((str(exc),)) from None
    return tuple(config.get("exclude_cwd", ()))


def with_automatic(
    transcript: SessionTranscript,
    ref: SessionRef,
    exclude_cwd: Sequence[str],
) -> SessionTranscript:
    """Startart aus der Rohquelle des Katalogeintrags festhalten."""
    automatic = is_automatic_session(ref.agent, ref.path, exclude_cwd)
    return replace(transcript, automatic=automatic)


def with_automatic_parts(
    parts: Sequence[tuple[SessionTranscript, int | None]],
    exclude_cwd: Sequence[str],
) -> tuple[tuple[SessionTranscript, int | None], ...]:
    """Startart je Teil einer per ID gelesenen Sitzung; die Quelle
    jedes Teils sucht der Katalog nach Anbieter, ID und Teilnummer."""
    marked = []
    for transcript, part in parts:
        refs = {
            ref.part: ref
            for ref in session_sources(
                transcript.agent, transcript.session_id
            )
        }
        if part not in refs:
            raise TranscriptError(
                ("Quelle der Sitzung nicht mehr auffindbar",)
            )
        marked.append(
            (with_automatic(transcript, refs[part], exclude_cwd), part)
        )
    return tuple(marked)
