"""Kleine synthetische Claude-Sitzungen (keine echten Inhalte)."""

import copy
import itertools
import json
from pathlib import Path

import pytest

from ki_dev.adapter.executors import claude_transcript
from ki_dev.adapter.executors.session_transcript import TranscriptError

SESSION = "1c0aaaaa-bbbb-cccc-dddd-eeeeffff0002"


def extract(rows_or_text):
    text = (
        rows_or_text
        if isinstance(rows_or_text, str)
        else jsonl(rows_or_text)
    )
    return claude_transcript.transcript_from_bytes(
        SESSION, text.encode("utf-8")
    )


def problems_of(rows_or_text) -> str:
    with pytest.raises(TranscriptError) as caught:
        extract(rows_or_text)
    return "\n".join(caught.value.problems)


def human(text="Frage", **overrides):
    entry = {
        "type": "user",
        "origin": {"kind": "human"},
        "turnOrigin": "human",
        "promptSource": "typed",
        "message": {"role": "user", "content": text},
    }
    return entry | overrides


_reply_ids = itertools.count(1)


def reply(
    text="Antwort",
    stop_reason="end_turn",
    effort="high",
    message_id=None,
):
    """Modellantwort; ohne ``message_id`` je Aufruf eine eigene."""
    return {
        "type": "assistant",
        "effort": effort,
        "message": {
            "id": message_id or f"msg_{next(_reply_ids)}",
            "role": "assistant",
            "model": "claude-test",
            "stop_reason": stop_reason,
            "content": [{"type": "text", "text": text}],
        },
    }


def queued(text="Nachtrag", kind="human", mode="prompt"):
    """Während einer Antwort getippte Eingabe (Warteschlange)."""
    return {
        "type": "attachment",
        "attachment": {
            "type": "queued_command",
            "prompt": text,
            "commandMode": mode,
            "origin": {"kind": kind},
        },
    }


def task_notification(
    text="<task-notification>fertig</task-notification>",
):
    return {
        "type": "user",
        "origin": {"kind": "task-notification"},
        "turnOrigin": "task_notification",
        "promptSource": "system",
        "message": {"role": "user", "content": text},
    }


def compact_summary(text="This session is being continued ..."):
    """Verdichtungszusammenfassung, wie Claude sie schreibt."""
    return {
        "type": "user",
        "userType": "external",
        "isVisibleInTranscriptOnly": True,
        "isCompactSummary": True,
        "message": {"role": "user", "content": text},
    }


def local_command(text="<command-name>/model</command-name>"):
    """Slash-Befehlszeile, wie Claude sie schreibt: ohne Herkunft."""
    return {
        "type": "user",
        "userType": "external",
        "message": {"role": "user", "content": text},
    }


def interruption(text="[Request interrupted by user]"):
    """Unterbrechungsmarke, wie Claude sie schreibt: ohne Herkunft."""
    return {
        "type": "user",
        "userType": "external",
        "message": {
            "role": "user",
            "content": [{"type": "text", "text": text}],
        },
    }


def tool_result():
    return {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "t",
                    "content": "x",
                }
            ],
        },
    }


def chain(entries, start_second=0):
    """uuid-Kette, sessionId und Zeitstempel ergaenzen."""
    rows, parent = [], None
    for index, entry in enumerate(entries, 1):
        second = start_second + index
        row = {
            "uuid": f"u{index}",
            "parentUuid": parent,
            "sessionId": SESSION,
            "timestamp": f"2026-10-05T10:00:{second:02d}.000Z",
            "isSidechain": False,
        } | entry
        rows.append(row)
        parent = row["uuid"]
    return rows


def dialog(pairs=2):
    entries = []
    for index in range(pairs):
        entries += [human(f"Frage {index}"), reply(f"Antwort {index}")]
    return chain(entries)


def compacted_dialog():
    """Verdichtete Sitzung: Claude schreibt nach Grenze (Zeile 5) und
    Zusammenfassung (Zeile 6) die Zeilen 2 bis 4 erneut, mit neuem
    ``parentUuid`` und zusätzlichem ``slug`` (Zeilen 7 bis 9)."""
    boundary = {"type": "system", "subtype": "compact_boundary"}
    before = [human("Frage 0"), reply("Antwort 0")]
    before += [human("Frage 1"), reply("Antwort 1")]
    rows = chain([*before, boundary, compact_summary()])
    rows[4]["parentUuid"] = None
    repeats = copy.deepcopy(rows[1:4])
    for row in repeats:
        row |= {"parentUuid": rows[5]["uuid"], "slug": "kleiner-test"}
    return rows + repeats


def jsonl(rows):
    return "".join(json.dumps(row) + "\n" for row in rows)


def write_session(
    root: Path, session_id: str, rows, project="-workspace"
):
    directory = root / project
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{session_id}.jsonl"
    path.write_text(jsonl(rows), encoding="utf-8")
    return path
