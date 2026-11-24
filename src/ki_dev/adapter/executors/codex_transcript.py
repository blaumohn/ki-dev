"""Codex-Transkriptadapter: Dialog aus einer Sitzungs-JSONL lesen.

Fachliches Vorbild: ``mdman-ai-session/adapters/codex_transcript.py``.
Zwei Formate, an den Daten erkannt: Traegt keine Zeile ``ordinal``,
liest ``codex_transcript_legacy`` das aeltere Format (CLI bis 0.146);
sonst gilt hier das heutige Format.
Eingangsvertrag heute: Benutzer-``UserMessage`` und Assistenten-
``final_answer``. Die fruehere strenge Dialogannahme (cg1: strikter
Wechsel und gleiche Anzahl) ist abgeloest: wiederholte Rollen,
Nachtraege und offene Dialogenden sind gueltig; T1/T2/T4 erscheinen nur
als Zaehler in ``diagnostics``. T0 (keine Nachricht), T3, T5-T8 und
Strukturfehler bleiben Fehler und werden
ohne Reparatur gemeldet; ein CLI-Versionswechsel ist damit nicht
bewiesen. Diagnosen nennen nur Pruefcode, Zeile, Feldpfad und Zaehler
-- nie Gespraechsinhalte.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

from .codex_sessions import (
    find_session_rollouts,
    resolve_codex_sessions_dir,
    validate_codex_session_id,
)
from .codex_transcript_common import (
    Findings,
    Hit,
    assistant_hit,
    check_not_empty,
    check_texts,
    get,
    join_texts,
    message_timestamp,
    suspect,
    to_messages,
)
from .codex_transcript_legacy import (
    LEGACY_PARSER_VERSION,
    SKIPPED_KEY,
    legacy_dialog,
)
from .session_config import session_environ
from .session_transcript import (
    SessionTranscript,
    TranscriptError,
    TranscriptMessage,
    decode_utf8,
    dialog_advisories,
    is_timestamp,
    line_count,
    parse_timestamp,
    validate_transcript,
)

AGENT = "codex"
PARSER_VERSION = "codex-dialog-2"


def read_codex_session(session_id: str) -> SessionTranscript:
    """Ein-/Ausgabegrenze: Umgebung und Datei nur hier gelesen.

    Erwartete Konfigurations- und Dateifehler werden zu bereinigten
    ``TranscriptError``; Ausnahmetexte des Betriebssystems (Pfade)
    gelangen nicht in die Meldung.
    """
    validate_codex_session_id(session_id)
    try:
        root = resolve_codex_sessions_dir(
            session_environ(os.environ), Path.home()
        )
    except (ValueError, RuntimeError) as exc:
        cause = _config_cause(exc)
        raise TranscriptError(
            (f"Codex-Sitzungsordner nicht bestimmbar: {cause}",)
        ) from None
    try:
        rollout = _single_rollout(root, session_id)
        data = rollout.read_bytes()
    except OSError as exc:
        raise TranscriptError(
            (f"Codex-Sitzung nicht lesbar ({type(exc).__name__})",)
        ) from None
    return transcript_from_bytes(session_id, data)


def _config_cause(exc: Exception) -> str:
    # ValueError stammt aus resolve_codex_sessions_dir und nennt nur
    # den Variablennamen; ein RuntimeError (kein Home) bleibt generisch.
    if isinstance(exc, ValueError):
        return str(exc)
    return "Home-Verzeichnis unbekannt"


def transcript_from_bytes(
    session_id: str, data: bytes
) -> SessionTranscript:
    """Reine Extraktion aus genau den Bytes, ueber die der Hash geht."""
    digest = hashlib.sha256(data).hexdigest()
    lines = decode_utf8(data).split("\n")
    findings = Findings()
    scan = _scan_lines(
        lines, data.endswith(b"\n"), session_id, findings
    )
    parser_version, messages, extra = _read_dialog(scan, findings)
    started_at = _started_at(scan.starts, findings)
    findings.raise_if_any(own_meta=bool(scan.starts))
    transcript = SessionTranscript(
        agent=AGENT,
        session_id=session_id,
        source_digest=digest,
        parser_version=parser_version,
        started_at=started_at,
        last_activity_at=_last_activity(started_at, messages),
        messages=messages,
        diagnostics={
            "lines": line_count(data),
            "user_messages": _count(messages, "user"),
            "assistant_messages": _count(messages, "assistant"),
            **dialog_advisories([m.role for m in messages]),
            **extra,
        },
    )
    validate_transcript(transcript)
    return transcript


def _read_dialog(
    scan: _Scan, findings: Findings
) -> tuple[str, tuple[TranscriptMessage, ...], dict[str, int]]:
    """Format an den Daten erkennen: ohne jedes ``ordinal`` gilt das
    aeltere Format, sonst das heutige mit allen Pruefungen."""
    if scan.has_ordinal:
        hits = _current_hits(scan.entries, findings)
        return PARSER_VERSION, _ordered_messages(hits, findings), {}
    legacy = legacy_dialog(scan.entries, findings)
    return (
        LEGACY_PARSER_VERSION,
        legacy.messages,
        {SKIPPED_KEY: legacy.skipped_without_phase},
    )


def _single_rollout(root: Path, session_id: str) -> Path:
    if not root.is_dir():
        raise TranscriptError(("Codex-Sitzungsordner existiert nicht",))
    found = find_session_rollouts(root, session_id)
    if not found:
        raise TranscriptError(("Codex-Sitzung nicht gefunden",))
    if len(found) > 1:
        raise TranscriptError(
            (f"Codex-Sitzung mehrdeutig ({len(found)} Treffer)",)
        )
    return found[0]


@dataclass
class _Scan:
    # Eintraege ohne session_meta, in Zeilenreihenfolge.
    entries: list[tuple[int, object]]
    # Belegte Startzeitpunkte aus session_meta dieser Sitzung.
    starts: list[tuple[int, str]]
    # Traegt irgendeine Zeile das Feld ordinal (heutiges Format)?
    has_ordinal: bool = False


def _scan_lines(
    lines: list[str],
    ends_with_newline: bool,
    session_id: str,
    findings: Findings,
) -> _Scan:
    scan = _Scan([], [])
    for number, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        try:
            entry = json.loads(raw)
        except (ValueError, RecursionError):
            partial = number == len(lines) and not ends_with_newline
            findings.add(
                "J1",
                "ungueltiges JSON",
                f"Zeile {number}"
                + (
                    " (letzte Zeile, evtl. unvollstaendig)"
                    if partial
                    else ""
                ),
            )
            continue
        if isinstance(entry, dict) and "ordinal" in entry:
            scan.has_ordinal = True
        if get(entry, "type") == "session_meta":
            _record_start(entry, number, session_id, scan, findings)
            continue
        scan.entries.append((number, entry))
    return scan


def _record_start(
    entry: dict,
    line: int,
    session_id: str,
    scan: _Scan,
    findings: Findings,
) -> None:
    # Nur session_meta mit passender id belegt den Start dieser Sitzung.
    if get(entry, "payload", "id") != session_id:
        return
    stamp = get(entry, "payload", "timestamp")
    if not is_timestamp(stamp):
        findings.add(
            "T8",
            "Zeitstempel fehlt oder ist ungueltig",
            f"Zeile {line} payload.timestamp",
        )
        return
    scan.starts.append((line, stamp))


def _current_hits(
    entries: list[tuple[int, object]], findings: Findings
) -> list[Hit]:
    hits = []
    for line, entry in entries:
        hit = _classify_entry(entry, line, findings)
        if hit is not None:
            hits.append(hit)
    return hits


def _classify_entry(
    entry: object, line: int, findings: Findings
) -> Hit | None:
    payload = get(entry, "payload")
    if not isinstance(payload, dict):
        return None
    kind = entry.get("type")
    if kind == "event_msg" and payload.get("type") == "item_completed":
        return _user_hit(entry, payload, line, findings)
    if (
        kind == "response_item"
        and payload.get("type") == "message"
        and payload.get("role") == "assistant"
    ):
        return assistant_hit(entry, payload, line, findings)
    return None


def _user_hit(
    entry: dict, payload: dict, line: int, findings: Findings
) -> Hit | None:
    item = payload.get("item")
    item_type = get(item, "type")
    if item_type == "UserMessage":
        text = join_texts(item.get("content"), "text")
        if text is None:
            suspect(findings, line, "payload.item.content")
            return None
        return Hit(
            line,
            "user",
            text,
            payload.get("turn_id"),
            entry.get("ordinal"),
            message_timestamp(entry, line, findings),
        )
    if isinstance(item_type, str) and "user" in item_type.lower():
        suspect(findings, line, "payload.item.type")
    return None


def _ordered_messages(
    hits: list[Hit], findings: Findings
) -> tuple[TranscriptMessage, ...]:
    check_not_empty(hits, findings)
    ordinals_ok = _check_ordinals(hits, findings)
    check_texts(hits, findings)
    if not ordinals_ok:
        return ()
    ordered = sorted(hits, key=lambda h: (h.ordinal, h.line))
    _check_turns(ordered, findings)
    return to_messages(ordered)


def _valid_ordinal(value: object) -> bool:
    if type(value) is int:
        return True
    return type(value) is float and math.isfinite(value)


def _check_ordinals(hits: list[Hit], findings: Findings) -> bool:
    seen: dict[object, int] = {}
    for hit in hits:
        if not _valid_ordinal(hit.ordinal):
            findings.add(
                "T3",
                "ordinal fehlt oder ist nicht endlich numerisch",
                f"Zeile {hit.line} ordinal",
            )
        elif hit.ordinal in seen:
            findings.add(
                "T3",
                "ordinal doppelt",
                f"Zeilen {seen[hit.ordinal]} und {hit.line} ordinal",
            )
        else:
            seen[hit.ordinal] = hit.line
    return not findings.has("T3")


def _check_turns(ordered: list[Hit], findings: Findings) -> None:
    # Turn-Paare sind nur bei sauberem Wechsel zuordenbar (wie T7 im
    # Vorbild); T4 selbst ist nur ein Zaehler.
    roles = [hit.role for hit in ordered]
    if dialog_advisories(roles)["T4_role_breaks"]:
        return
    for user, assistant in zip(
        ordered[0::2], ordered[1::2], strict=False
    ):
        if user.turn and assistant.turn and user.turn != assistant.turn:
            findings.add(
                "T7",
                "turn_id von Benutzer und Assistent ungleich",
                f"Zeilen {user.line} und {assistant.line}",
            )


def _started_at(
    starts: list[tuple[int, str]], findings: Findings
) -> str | None:
    if len({parse_timestamp(stamp) for _, stamp in starts}) > 1:
        findings.add(
            "T8",
            "session_meta nennt widerspruechliche Startzeiten",
            "Zeilen " + ", ".join(str(line) for line, _ in starts),
        )
        return None
    return starts[0][1] if starts else None


def _last_activity(
    started_at: str | None, messages: tuple[TranscriptMessage, ...]
) -> str | None:
    stamps = [m.timestamp for m in messages if m.timestamp is not None]
    if started_at is not None:
        stamps.append(started_at)
    return max(stamps, key=parse_timestamp, default=None)


def _count(messages: tuple[TranscriptMessage, ...], role: str) -> int:
    return sum(m.role == role for m in messages)
