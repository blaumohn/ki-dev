"""Aelteres Codex-Rolloutformat ohne ``ordinal`` (CLI bis 0.146).

Erkennung und Einstieg liegen in ``codex_transcript``: Traegt keine
Zeile der Datei das Feld ``ordinal``, liest es diesen Leser.

- Benutzer: ``event_msg`` mit ``payload.type=user_message``, Text in
  ``payload.message`` (String). ``response_item`` mit ``role=user``
  (Umgebung, Anweisungen) wird nicht gelesen.
- Assistent: ``response_item`` ``message`` ``role=assistant``. Mit
  ``phase`` gilt die heutige Regel; fehlt das Feld ``phase``, ist je
  Turn nur die letzte solche Nachricht die Antwort, fruehere werden
  ausgelassen und gezaehlt. Turnende: naechstes ``user_message``,
  ``task_complete``, ``turn_aborted`` oder Dateiende.
- Reihenfolge ist die Zeilenreihenfolge; ``ordinal`` bleibt ``None``,
  ``turn_id`` fehlt, T3 und T7 greifen nicht.
"""

from __future__ import annotations

from dataclasses import dataclass

from .codex_transcript_common import (
    Findings,
    Hit,
    assistant_hit,
    assistant_text_hit,
    check_not_empty,
    check_texts,
    get,
    message_timestamp,
    suspect,
    to_messages,
)
from .session_transcript import TranscriptMessage

LEGACY_PARSER_VERSION = "codex-legacy-1"
SKIPPED_KEY = "assistant_without_phase_skipped"
_TURN_ENDS = {"task_complete", "turn_aborted"}


@dataclass(frozen=True)
class LegacyDialog:
    messages: tuple[TranscriptMessage, ...]
    skipped_without_phase: int


def legacy_dialog(
    entries: list[tuple[int, object]], findings: Findings
) -> LegacyDialog:
    """Dialog in Zeilenreihenfolge aus den Eintraegen ohne
    ``session_meta``."""
    turn = _Turn()
    hits: list[Hit] = []
    for line, entry in entries:
        payload = get(entry, "payload")
        if not isinstance(payload, dict):
            continue
        kind = entry.get("type")
        event = payload.get("type")
        if kind == "event_msg" and event == "user_message":
            hits.extend(turn.close())
            hits.extend(_user_hit(entry, payload, line, findings))
        elif kind == "event_msg" and event in _TURN_ENDS:
            hits.extend(turn.close())
        elif _is_assistant_message(kind, payload):
            hits.extend(turn.assistant(entry, payload, line, findings))
    hits.extend(turn.close())
    hits.sort(key=lambda hit: hit.line)
    check_not_empty(hits, findings)
    check_texts(hits, findings)
    return LegacyDialog(to_messages(hits), turn.skipped)


def _is_assistant_message(kind: object, payload: dict) -> bool:
    return (
        kind == "response_item"
        and payload.get("type") == "message"
        and payload.get("role") == "assistant"
    )


class _Turn:
    """Haelt die letzte Antwort ohne ``phase`` bis zum Turnende."""

    def __init__(self) -> None:
        self._pending: Hit | None = None
        self._open = False
        self.skipped = 0

    def assistant(
        self, entry: dict, payload: dict, line: int, findings: Findings
    ) -> list[Hit]:
        if "phase" in payload:
            hit = assistant_hit(entry, payload, line, findings)
            return [hit] if hit else []
        if self._open:
            self.skipped += 1
        self._pending = assistant_text_hit(
            entry, payload, line, findings
        )
        self._open = True
        return []

    def close(self) -> list[Hit]:
        pending = self._pending
        self._pending = None
        self._open = False
        return [pending] if pending else []


def _user_hit(
    entry: dict, payload: dict, line: int, findings: Findings
) -> list[Hit]:
    text = payload.get("message")
    if not isinstance(text, str):
        suspect(findings, line, "payload.message")
        return []
    stamp = message_timestamp(entry, line, findings)
    return [Hit(line, "user", text, None, None, stamp)]
