"""Datierte JSONL-Snapshots: Metadatenkopf, dann Nachrichten.

Identität eines Stands: (agent, session_id, source_digest). Die
Parserversion (``parser_version``), der Projektordner (``project``),
die Startart (``automatic``) und die antwortenden Modelle
(``model_usage``) stehen im Kopf, gehören aber nicht dazu. Ein Kopf
ohne Schlüssel ``model_usage`` heißt: Angabe fehlt (älterer Snapshot);
``null`` heißt: der Anbieter erfasst sie nicht.
Ablage und Dateiname stehen in ``session_snapshot_store``.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path

from jsonschema import Draft202012Validator

from ki_dev.adapter.executors.session_transcript import (
    TEXT_SCHEMA,
    TIMESTAMP_SCHEMA,
    ModelUse,
    SessionTranscript,
    TranscriptError,
    TranscriptMessage,
    require_started_at,
    schema_problem,
    validate_transcript,
)

FORMAT_VERSION = 1
TITLE_MAX_CHARS = 120
SLUG_MAX_CHARS = 40
_MESSAGE_FIELDS = (
    "position",
    "ordinal",
    "role",
    "text",
    "source_line",
    "timestamp",
)
_MODEL_USE_FIELDS = {"model", "effort", "responses"}
_TRANSLITERATION = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}
)

# Altformat der ersten handoff-map-Ablage: nur Nachrichtenzeilen, die
# Identitaet steht im Pfad <agent>/<session_id>/<digest>-<parser>.jsonl.
LEGACY_FORMAT = "handoff-v0"
_LEGACY_NAME = re.compile(r"(?P<digest>[0-9a-f]{64})-(?P<parser>.+)")

_TITLE_SCHEMA = TEXT_SCHEMA | {"maxLength": TITLE_MAX_CHARS}
_HEADER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "type",
        "version",
        "agent",
        "session_id",
        "started_at",
        "last_activity_at",
        "title",
        "source_digest",
        "parser_version",
        "diagnostics",
    ],
    # Uebrige Felder prueft der gemeinsame Transkriptvertrag.
    "properties": {
        "type": {"const": "transcript_meta"},
        "version": {"const": FORMAT_VERSION},
        "agent": {},
        "session_id": {},
        "started_at": TIMESTAMP_SCHEMA,
        "last_activity_at": {},
        "title": {"anyOf": [_TITLE_SCHEMA, {"type": "null"}]},
        # Optional, damit Snapshots ohne diese Felder lesbar bleiben.
        "project": {},
        "automatic": {},
        "model_usage": {},
        "source_digest": {},
        "parser_version": {},
        "diagnostics": {},
    },
}
_MESSAGE_LINE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["type", *_MESSAGE_FIELDS],
    "properties": {"type": {"const": "message"}}
    | {field: {} for field in _MESSAGE_FIELDS},
}
_SNAPSHOT_SCHEMA = {
    "type": "array",
    "minItems": 2,
    "prefixItems": [_HEADER_SCHEMA],
    "items": _MESSAGE_LINE_SCHEMA,
}
_VALIDATOR = Draft202012Validator(_SNAPSHOT_SCHEMA)
_TITLE_VALIDATOR = Draft202012Validator(_TITLE_SCHEMA)


class SnapshotError(RuntimeError):
    """Snapshot nicht ablegbar, nicht lesbar oder widerspruechlich.

    Meldungen nennen Datei, Zeile, Feldpfad und Regel, nie Inhalte.
    """


class SnapshotContractError(SnapshotError):
    """Das Transkript des Snapshots verletzt seinen Vertrag (etwa
    nicht fortlaufende Positionen); die Zeilen selbst sind gültig."""


class SnapshotTitleError(SnapshotError):
    """Angegebener Titel ist ungültig oder ergibt keinen Dateinamen."""


@dataclass(frozen=True)
class Snapshot:
    """Gelesener Snapshot mit optionalem Titel.

    ``model_usage_recorded`` ist wahr, wenn der Kopf den Schlüssel
    ``model_usage`` enthält (auch mit ``null``); im Altformat falsch.
    """

    format: str
    title: str | None
    transcript: SessionTranscript
    model_usage_recorded: bool


def serialize_snapshot(
    transcript: SessionTranscript,
    title: str | None,
    *,
    model_usage_recorded: bool = True,
) -> bytes:
    """Geprüften Kopf und Nachrichten deterministisch serialisieren.

    Ohne ``model_usage_recorded`` fehlt der Schlüssel ``model_usage`` im
    Kopf, damit ein älterer Snapshot nicht als „nicht erfasst“ gilt.
    """
    if title is not None:
        validate_title(title)
    try:
        validate_transcript(transcript)
        require_started_at(transcript)
    except TranscriptError as exc:
        raise SnapshotError(
            "Transkript verletzt den Vertrag: "
            + "; ".join(exc.problems)
        ) from None
    lines = [_header(transcript, title, model_usage_recorded)] + [
        {"type": "message"} | _message_fields(message)
        for message in transcript.messages
    ]
    _check_document(lines, "Snapshot")
    return "".join(
        json.dumps(line, ensure_ascii=False, allow_nan=False) + "\n"
        for line in lines
    ).encode("utf-8")


def validate_title(title: object) -> None:
    if not isinstance(title, str) or any(
        True for _ in _TITLE_VALIDATOR.iter_errors(title)
    ):
        raise SnapshotTitleError(
            "--title muss nichtleerer Text bis "
            f"{TITLE_MAX_CHARS} Zeichen sein"
        )
    title_slug(title)


def title_slug(title: str) -> str:
    """Sicherer, deterministischer Dateislug; nie aus Prompttext."""
    folded = unicodedata.normalize(
        "NFKD", title.lower().translate(_TRANSLITERATION)
    )
    ascii_text = folded.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    slug = slug[:SLUG_MAX_CHARS].rstrip("-")
    if not slug:
        raise SnapshotTitleError(
            "--title ergibt keinen Dateinamen; Buchstaben oder Ziffern "
            "verwenden"
        )
    return slug


def read_snapshot(path: Path) -> Snapshot:
    """Version 1 und bekanntes Altformat prüfen; andere ablehnen."""
    lines = _parse_lines(path)
    first = lines[0] if lines else None
    if isinstance(first, dict) and "type" in first:
        return _snapshot_v1(lines, path)
    if lines and all(
        isinstance(line, dict) and set(line) == set(_MESSAGE_FIELDS)
        for line in lines
    ):
        return _snapshot_legacy(lines, path)
    keys = sorted(first) if isinstance(first, dict) else []
    raise SnapshotError(
        f"{path.name}: unbekanntes Snapshot-Format "
        f"(Schluessel Zeile 1: {', '.join(keys) or '-'})"
    )


def _header(
    transcript: SessionTranscript,
    title: str | None,
    model_usage_recorded: bool,
) -> dict:
    header = {
        "type": "transcript_meta",
        "version": FORMAT_VERSION,
        "agent": transcript.agent,
        "session_id": transcript.session_id,
        "started_at": transcript.started_at,
        "last_activity_at": transcript.last_activity_at,
        "title": title,
        "project": transcript.project,
        "automatic": transcript.automatic,
        "model_usage": _model_usage_lines(transcript.model_usage),
        "source_digest": transcript.source_digest,
        "parser_version": transcript.parser_version,
        "diagnostics": dict(transcript.diagnostics),
    }
    if not model_usage_recorded:
        del header["model_usage"]
    return header


def _model_usage_lines(usage: tuple[ModelUse, ...] | None):
    return None if usage is None else [asdict(use) for use in usage]


def _message_fields(message: TranscriptMessage) -> dict:
    return {field: getattr(message, field) for field in _MESSAGE_FIELDS}


def _check_document(lines: list, label: str) -> None:
    errors = sorted(
        _VALIDATOR.iter_errors(lines),
        key=lambda e: [str(p) for p in e.absolute_path],
    )
    if errors:
        # Feldpfad [0] ist Zeile 1 usw.; Werte erscheinen nie.
        raise SnapshotError(
            f"{label}: "
            + "; ".join(_line_problem(e) for e in errors[:5])
        )


def _line_problem(error) -> str:
    path = error.absolute_path
    if path and isinstance(path[0], int):
        return f"Zeile {path[0] + 1}: {schema_problem(error)}"
    return schema_problem(error)


def _parse_lines(path: Path) -> list:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise SnapshotError(
            f"{path.name}: nicht lesbar ({type(exc).__name__})"
        ) from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise SnapshotError(
            f"{path.name}: kein gueltiges UTF-8"
        ) from None
    lines = []
    for number, raw in enumerate(text.splitlines(), start=1):
        try:
            lines.append(json.loads(raw))
        except ValueError:
            raise SnapshotError(
                f"{path.name}: Zeile {number} ist kein JSON"
            ) from None
    if not lines:
        raise SnapshotError(f"{path.name}: leer")
    return lines


def _snapshot_v1(lines: list, path: Path) -> Snapshot:
    _check_document(lines, path.name)
    header = lines[0]
    transcript = SessionTranscript(
        agent=header["agent"],
        session_id=header["session_id"],
        source_digest=header["source_digest"],
        parser_version=header["parser_version"],
        started_at=header["started_at"],
        last_activity_at=header["last_activity_at"],
        messages=_messages(lines[1:]),
        diagnostics=header["diagnostics"],
        project=header.get("project"),
        automatic=header.get("automatic"),
        model_usage=_model_usage(header.get("model_usage")),
    )
    _validate(transcript, path)
    return Snapshot(
        f"v{FORMAT_VERSION}",
        header["title"],
        transcript,
        model_usage_recorded="model_usage" in header,
    )


def _snapshot_legacy(lines: list, path: Path) -> Snapshot:
    match = _LEGACY_NAME.fullmatch(path.stem)
    if match is None or len(path.parts) < 3:
        raise SnapshotError(
            f"{path.name}: Altformat {LEGACY_FORMAT} nur unter "
            "<agent>/<session_id>/<digest>-<parser>.jsonl lesbar"
        )
    transcript = SessionTranscript(
        agent=path.parent.parent.name,
        session_id=path.parent.name,
        source_digest=match["digest"],
        parser_version=match["parser"],
        started_at=None,
        last_activity_at=None,
        messages=_messages(lines),
        diagnostics={},
    )
    _validate(transcript, path)
    return Snapshot(
        LEGACY_FORMAT, None, transcript, model_usage_recorded=False
    )


def _model_usage(value: object) -> object:
    """Kopfangabe in ``ModelUse``; Ungültiges bleibt roh und scheitert
    am Transkriptvertrag (mit Feldpfad) statt an der Umwandlung."""
    if not isinstance(value, list):
        return value
    return tuple(
        ModelUse(**item)
        if isinstance(item, dict) and set(item) == _MODEL_USE_FIELDS
        else item
        for item in value
    )


def _messages(lines: list) -> tuple[TranscriptMessage, ...]:
    return tuple(
        TranscriptMessage(**{f: line[f] for f in _MESSAGE_FIELDS})
        for line in lines
    )


def _validate(transcript: SessionTranscript, path: Path) -> None:
    try:
        validate_transcript(transcript)
    except TranscriptError as exc:
        raise SnapshotContractError(
            f"{path.name}: " + "; ".join(exc.problems)
        ) from None
