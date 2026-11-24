"""Anbieterneutraler Einstieg in Sitzungstranskripte.

Unabhaengig von ``cli_transports()``: ein Anbieter kann Turns
ausfuehren, ohne Transkripte zu liefern, und umgekehrt. Jede
anbieterspezifische Einzelheit bleibt hinter dieser Dispatch-Grenze.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from .claude_sessions import validate_claude_session_id
from .claude_transcript import (
    transcript_from_bytes as claude_from_bytes,
)
from .codex_sessions import validate_codex_session_id
from .codex_transcript import read_codex_session
from .codex_transcript import transcript_from_bytes as codex_from_bytes
from .session_catalog import SessionRef, session_sources
from .session_parts import PARTED_AGENTS, SessionPartsError
from .session_transcript import (
    SessionTranscript,
    TranscriptError,
    TranscriptRequestError,
)

_VALIDATORS: dict[str, Callable[[str], None]] = {
    "codex": validate_codex_session_id,
    "claude": validate_claude_session_id,
}
# Anbieter mit Teilen (PARTED_AGENTS) lesen ueber den Katalog.
_READERS: dict[str, Callable[[str], SessionTranscript]] = {
    "codex": read_codex_session,
}
_PARSERS: dict[str, Callable[[str, bytes], SessionTranscript]] = {
    "codex": codex_from_bytes,
    "claude": claude_from_bytes,
}


def transcript_agents() -> tuple[str, ...]:
    """Anbieter, deren Sitzungen als Transkript gelesen werden."""
    return tuple(_PARSERS)


def validate_agent(agent: str) -> None:
    """Prueft den Anbieter ohne Datei- oder Umgebungszugriff."""
    if agent not in _PARSERS:
        raise TranscriptRequestError(
            f"Transkriptanbieter {agent!r} wird nicht unterstuetzt; "
            f"unterstuetzt: {', '.join(transcript_agents())}"
        )


def validate_session_request(agent: str, session_id: str) -> None:
    """Prueft Anbieter und ID ohne Datei- oder Umgebungszugriff."""
    validate_agent(agent)
    try:
        _VALIDATORS[agent](session_id)
    except ValueError as exc:
        raise TranscriptRequestError(str(exc)) from None


def read_session_transcript(
    agent: str, session_id: str
) -> SessionTranscript:
    """Sitzung des Anbieters lesen, pruefen und normalisieren.

    Liegt die ID in mehreren Teilen, ist das ``SessionPartsError``;
    die Teile liest ``read_session_parts``.
    """
    validate_session_request(agent, session_id)
    if agent not in PARTED_AGENTS:
        return _READERS[agent](session_id)
    refs = _found_sources(agent, session_id)
    if len(refs) > 1:
        raise SessionPartsError(agent, len(refs))
    return read_ref(refs[0])


def read_session_parts(
    agent: str, session_id: str
) -> tuple[tuple[SessionTranscript, int | None], ...]:
    """Jeden Teil der ID mit seiner Nummer, nach Nummer geordnet;
    ohne Teile genau einen."""
    validate_session_request(agent, session_id)
    if agent not in PARTED_AGENTS:
        return ((_READERS[agent](session_id), None),)
    refs = sorted(
        _found_sources(agent, session_id), key=lambda r: r.part or 0
    )
    return tuple((read_ref(ref), ref.part) for ref in refs)


def read_ref(ref: SessionRef) -> SessionTranscript:
    """Genau die Quelle des Katalogeintrags lesen und normalisieren."""
    return parse_session_source(ref, read_session_source(ref))


def read_session_source(ref: SessionRef) -> bytes:
    """Katalogquelle direkt lesen; Konfiguration und Suche entfallen."""
    try:
        return ref.path.read_bytes()
    except OSError as exc:
        raise TranscriptError(
            (
                f"{ref.agent}-Sitzung nicht lesbar "
                f"({type(exc).__name__})",
            )
        ) from None


def parse_session_source(
    ref: SessionRef, data: bytes
) -> SessionTranscript:
    """Quelle normalisieren und mehrdeutige IDs ablehnen."""
    validate_session_request(ref.agent, ref.session_id)
    if ref.ambiguous:
        raise TranscriptError(
            (f"{ref.agent}-Sitzungsdatei ist mehrdeutig",)
        )
    transcript = _PARSERS[ref.agent](ref.session_id, data)
    return replace(transcript, project=ref.project)


def _found_sources(
    agent: str, session_id: str
) -> tuple[SessionRef, ...]:
    refs = session_sources(agent, session_id)
    if not refs:
        raise TranscriptError((f"{agent}-Sitzung nicht gefunden",))
    return refs
