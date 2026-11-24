"""Anbieterübergreifende Metadaten aus dem Rohvorspann lesen."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .claude_transcript_schema import HUMAN_INPUT, SDK_INPUT


@dataclass(frozen=True)
class SessionHeader:
    cwd: str | None = None
    subagent: bool = False
    codex_exec: bool = False
    first_user_text: str | None = None
    claude_sdk_input: bool = False
    later_human_input: bool = False


class _DamagedRow(Exception):
    """Zeile ist kein JSON-Objekt."""


def read_session_header(agent: str, path: Path) -> SessionHeader:
    """Unbekannter Vorspann bleibt für die Dialogprüfung ungeklärt.

    Beginnt eine Claude-Sitzung mit einer SDK-Eingabe, wird der Rest
    der Datei nach menschlichen Eingaben durchsucht; sonst endet das
    Lesen mit der ersten Eingabe.
    """
    try:
        with path.open(encoding="utf-8") as handle:
            return _read_header(agent, iter(handle))
    except (OSError, UnicodeError, json.JSONDecodeError, _DamagedRow):
        # Unklassifiziert lassen; die Dialogprüfung meldet Lesefehler.
        return SessionHeader()


def _read_header(agent: str, lines: Iterator[str]) -> SessionHeader:
    cwd = None
    subagent = codex_exec = False
    for line in lines:
        row = _row(line)
        meta = row.get("payload") if agent == "codex" else row
        if isinstance(meta, dict):
            if cwd is None and isinstance(meta.get("cwd"), str):
                cwd = meta["cwd"]
            source = meta.get("source")
            if isinstance(source, dict) and "subagent" in source:
                subagent = True
            codex_exec = codex_exec or _codex_exec(agent, row, source)
        text = _user_text(agent, row)
        if text is not None:
            sdk = agent == "claude" and SDK_INPUT.is_valid(row)
            return SessionHeader(
                cwd,
                subagent,
                codex_exec,
                text,
                claude_sdk_input=sdk,
                later_human_input=sdk and _human_input_follows(lines),
            )
    return SessionHeader(cwd, subagent, codex_exec)


def _codex_exec(agent: str, row: dict, source: object) -> bool:
    """``codex exec`` vermerkt den nicht-interaktiven Start im Kopf."""
    return (
        agent == "codex"
        and row.get("type") == "session_meta"
        and source == "exec"
    )


def _human_input_follows(lines: Iterator[str]) -> bool:
    return any(HUMAN_INPUT.is_valid(_row(line)) for line in lines)


def _row(line: str) -> dict:
    row = json.loads(line)
    if not isinstance(row, dict):
        raise _DamagedRow
    return row


def _user_text(agent: str, row: dict) -> str | None:
    if agent == "claude":
        if row.get("type") != "user" or row.get("isMeta"):
            return None
        message = row.get("message")
    else:
        payload = row.get("payload")
        if not isinstance(payload, dict):
            return None
        if row.get("type") != "event_msg":
            return None
        if payload.get("type") == "user_message":
            text = payload.get("message")
            return text if isinstance(text, str) else None
        message = payload.get("item")
        if not isinstance(message, dict):
            return None
        if message.get("type") != "UserMessage":
            return None
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = [
            part["text"]
            for part in content
            if isinstance(part, dict)
            and part.get("type") in ("text", "input_text")
            and isinstance(part.get("text"), str)
        ]
        if texts:
            return "\n".join(texts)
    return None
