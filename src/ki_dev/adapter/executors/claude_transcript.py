"""Claude-Transkriptadapter: Dialog aus einer Sitzungs-JSONL lesen.

Fachliches Vorbild: ``mdman-ai-session/adapters/claude_transcript.py``
und ``docs/transkript-pruefungen.md``. Uebernommen werden menschliche
Eingaben, waehrend einer Antwort getippte Eingaben (Anhang
``queued_command`` mit ``origin.kind`` human) und
``end_turn``-Textbloecke. Technische Aufgabenmeldungen
werden nur bei belegter Herkunft (``origin.kind``, ``turnOrigin``,
``promptSource`` und String-Inhalt) ausgelassen und gezaehlt,
Slash-Befehlszeilen nur ohne jede Herkunftsangabe; ein XML-Tag allein
belegt nichts, menschliche Zitate bleiben. Geplante Weckrufe (/loop)
werden nur mit ``turnOrigin`` scheduled, ``scheduledTaskId`` und ohne
``origin`` und ``promptSource`` ausgelassen und gezaehlt. Zeitstempel
sind optional; ``sessionId`` muss der angeforderten Sitzung
entsprechen. Wiederholte Rollen und offene Eingaben
sind gueltig und werden gezaehlt. Unbekannte Herkunft, ungueltiges JSON
und leere Transkripte sind Fehler. Claude kennt keine Quellordinals;
``ordinal`` bleibt ``None``. Keine Rekonstruktion von Resume-/Fork-
Zweigen. Ein erneut geschriebener Eintrag mit schon gesehener ``uuid``
wird ausgelassen und gezaehlt, wenn er nur in ``parentUuid``,
``message.usage`` und ``slug`` vom ersten abweicht; jede andere
Abweichung ist ein Fehler. Diagnosen nennen nur Zeile, Feldpfad,
Regel, bekannte Kennzeichen und Zaehler -- nie Gespraechsinhalte.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterator

from .claude_model_usage import ModelUsage
from .claude_transcript_content import classify_content
from .claude_transcript_schema import (
    ENVELOPE,
    MESSAGE,
    QUEUED_COMMAND,
    QUEUED_HUMAN_PROMPT,
    line_error,
    validate_record,
)
from .session_transcript import (
    EmptyTranscriptError,
    SessionTranscript,
    TranscriptMessage,
    decode_utf8,
    dialog_advisories,
    is_timestamp,
    line_count,
    parse_timestamp,
    validate_transcript,
)

AGENT = "claude"
PARSER_VERSION = "claude-dialog-3"


def transcript_from_bytes(
    session_id: str, data: bytes
) -> SessionTranscript:
    """Reine Extraktion aus genau den Bytes, ueber die der Hash geht."""
    digest = hashlib.sha256(data).hexdigest()
    lines = decode_utf8(data).split("\n")
    stats: Counter[str] = Counter()
    usage = ModelUsage()
    rows, stamps = _extract(
        lines, data.endswith(b"\n"), session_id, stats, usage
    )
    messages = tuple(
        TranscriptMessage(
            ordinal=None,
            role=role,
            text=text,
            source_line=line,
            position=position,
            timestamp=stamp,
        )
        for position, (line, role, text, stamp) in enumerate(rows, 1)
    )
    transcript = SessionTranscript(
        agent=AGENT,
        session_id=session_id,
        source_digest=digest,
        parser_version=PARSER_VERSION,
        started_at=min(stamps, key=parse_timestamp, default=None),
        last_activity_at=max(stamps, key=parse_timestamp, default=None),
        messages=messages,
        diagnostics={
            "lines": line_count(data),
            "user_messages": sum(m.role == "user" for m in messages),
            "assistant_messages": sum(
                m.role == "assistant" for m in messages
            ),
            **dialog_advisories([m.role for m in messages]),
            **stats,
        },
        model_usage=usage.result(),
    )
    validate_transcript(transcript)
    return transcript


def _extract(
    lines: list[str],
    ends_with_newline: bool,
    session_id: str,
    stats: Counter[str],
    usage: ModelUsage,
) -> tuple[list[tuple[int, str, str, str | None]], list[str]]:
    """Dialogzeilen und vorhandene Zeitstempel der Sitzungsbeitraege.

    Jede gelieferte assistant-Zeile geht an ``usage``, auch ohne
    Dialogtext (etwa nur tool_use oder thinking).

    Die Zeitstempel stammen aus den Beitraegen der Sitzung selbst
    (``timestamp`` je user-/assistant-Eintrag), nie aus Datei- oder
    Exportdaten. Ein fehlender Zeitstempel bleibt fehlend.
    """
    rows, stamps = [], []
    pending = False
    for number, entry in _message_records(
        lines, ends_with_newline, session_id, stats
    ):
        if "timestamp" in entry:
            stamps.append(entry["timestamp"])
        else:
            stats["records_without_timestamp"] += 1
        if entry["type"] == "assistant":
            usage.add(entry, number, stats)
        result = (
            _classify_queued(entry, stats)
            if entry["type"] == "attachment"
            else classify_content(entry, number, stats)
        )
        if result is not None:
            pending = _record_dialog(
                rows, number, entry, result, stats, pending
            )
    stats["human_input_pending_at_eof"] = int(pending)
    if not rows:
        raise EmptyTranscriptError(
            ("keine Transkriptbeitraege gefunden",)
        )
    return rows, stamps


def _message_records(
    lines: list[str],
    ends_with_newline: bool,
    session_id: str,
    stats: Counter[str],
) -> Iterator[tuple[int, dict]]:
    seen: dict[str, str] = {}
    parents: list[str] = []
    for number, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        entry = _parse(
            raw, number, number == len(lines), ends_with_newline
        )
        validate_record(ENVELOPE, entry, number)
        stats["records"] += 1
        if _check_lineage(entry, number, seen, parents):
            stats["repeated_uuid_records_skipped"] += 1
            continue
        if _is_queued_command(entry):
            validate_record(QUEUED_COMMAND, entry, number)
            _check_session(entry, number, session_id)
            yield number, entry
            continue
        if entry["type"] not in {"user", "assistant"}:
            continue
        validate_record(MESSAGE, entry, number)
        _check_message(entry, number, session_id)
        yield number, entry
    stats["branch_points"] = sum(
        n > 1 for n in Counter(parents).values()
    )


def _is_queued_command(entry: dict) -> bool:
    attachment = entry.get("attachment")
    return (
        entry["type"] == "attachment"
        and isinstance(attachment, dict)
        and attachment.get("type") == "queued_command"
    )


def _classify_queued(
    entry: dict, stats: Counter[str]
) -> tuple[str, str, str] | None:
    """Getippte Eingabe aus der Warteschlange; Übriges nur zählen."""
    if entry["isSidechain"]:
        stats["sidechain_or_meta_excluded"] += 1
        return None
    if not QUEUED_HUMAN_PROMPT.is_valid(entry):
        stats["queued_commands_excluded"] += 1
        return None
    stats["queued_human_prompts"] += 1
    return "user", entry["attachment"]["prompt"], "input"


def _record_dialog(
    rows: list[tuple[int, str, str, str | None]],
    number: int,
    entry: dict,
    result: tuple[str, str, str],
    stats: Counter[str],
    pending: bool,
) -> bool:
    role, text, phase = result
    if not text.strip():
        raise line_error(number, "leerer Transkripttext")
    if role == "user":
        if pending:
            stats["human_inputs_without_final_before_next_input"] += 1
        pending = True
    elif phase == "final":
        pending = False
    if role == "assistant":
        stats[f"{phase}_text_records"] += 1
        if phase != "final":
            return pending
    rows.append((number, role, text, entry.get("timestamp")))
    return pending


def _parse(raw: str, number: int, last: bool, ends_with_newline: bool):
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        partial = last and not ends_with_newline
        raise line_error(
            number,
            "ungueltiges JSON"
            + (
                " (letzte Zeile, evtl. unvollstaendig)"
                if partial
                else ""
            ),
        ) from None


def _check_lineage(
    entry: dict, number: int, seen: dict[str, str], parents: list[str]
) -> bool:
    """Abstammung pruefen; True, wenn der Eintrag eine Wiederholung ist.

    Eine Wiederholung hat eine schon gesehene ``uuid`` und denselben
    Vergleichsschluessel wie der erste Eintrag; ihr ``parentUuid``
    wird weder geprueft noch gezaehlt.
    """
    if "uuid" not in entry:
        return False
    uuid = entry["uuid"]
    key = _repeat_key(entry)
    if uuid in seen:
        if seen[uuid] != key:
            raise line_error(number, "doppelte uuid")
        return True
    parent = entry.get("parentUuid")
    if parent is not None and parent not in seen:
        raise line_error(
            number, "parentUuid fehlt oder steht nicht davor"
        )
    seen[uuid] = key
    if parent is not None:
        parents.append(parent)
    return False


def _repeat_key(entry: dict) -> str:
    """Hash ohne ``parentUuid``, ``slug`` und ``message.usage``.

    Nach einer Verdichtung schreibt die Claude CLI die letzten
    Eintraege erneut, mit neuem ``parentUuid`` und zusaetzlichem
    ``slug``; beide gehoeren nicht zum Inhalt der Nachricht.
    Der Eintrag bleibt unveraendert; gespeichert wird nur der Hash.
    """
    rest = {
        k: v
        for k, v in entry.items()
        if k not in {"parentUuid", "slug"}
    }
    message = rest.get("message")
    if isinstance(message, dict):
        rest["message"] = {
            k: v for k, v in message.items() if k != "usage"
        }
    canonical = json.dumps(rest, sort_keys=True)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def _check_session(entry: dict, number: int, session_id: str) -> None:
    # Deckt auch gemischte Sitzungen ab; der Wert bleibt ungenannt.
    if entry["sessionId"] != session_id:
        raise line_error(
            number, "sessionId passt nicht zur angeforderten Sitzung"
        )
    if "timestamp" in entry and not is_timestamp(entry["timestamp"]):
        raise line_error(number, "ungueltiges Feld timestamp (Datum)")


def _check_message(entry: dict, number: int, session_id: str) -> None:
    _check_session(entry, number, session_id)
    if entry["message"]["role"] != entry["type"]:
        raise line_error(
            number, "type und message.role widersprechen sich"
        )
