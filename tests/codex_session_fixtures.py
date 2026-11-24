"""Kleine synthetische Codex-Sitzungen (keine echten Inhalte)."""

import json
from pathlib import Path

SECRET = "SENTINEL-GEHEIMER-GESPRAECHSINHALT"


def user(ordinal, turn="t1", text="Frage", **overrides):
    entry = {
        "type": "event_msg",
        "ordinal": ordinal,
        "payload": {
            "type": "item_completed",
            "turn_id": turn,
            "item": {
                "type": "UserMessage",
                "content": [{"type": "text", "text": text}],
            },
        },
    }
    return entry | overrides


def assistant(ordinal, turn="t1", text="Antwort", phase="final_answer"):
    return {
        "type": "response_item",
        "ordinal": ordinal,
        "payload": {
            "type": "message",
            "role": "assistant",
            "phase": phase,
            "internal_chat_message_metadata_passthrough": {
                "turn_id": turn
            },
            "content": [{"type": "output_text", "text": text}],
        },
    }


def session_meta(session_id, timestamp="2026-09-17T09:10:35Z"):
    """Belegter Sitzungsbeginn (fuer datierte Snapshots)."""
    return {
        "type": "session_meta",
        "payload": {"id": session_id, "timestamp": timestamp},
    }


def noise():
    """Bekannte irrelevante Ereignisse."""
    return [
        {"type": "turn_context", "payload": {"cwd": "/x"}},
        {"type": "event_msg", "payload": {"type": "token_count"}},
        {
            "type": "response_item",
            "payload": {"type": "function_call", "name": "f"},
        },
    ]


def dialog(pairs=2):
    rows = []
    for index in range(pairs):
        turn = f"t{index}"
        rows.append(user(2 * index + 1, turn, f"Frage {index}"))
        rows.append(assistant(2 * index + 2, turn, f"Antwort {index}"))
    return rows


def jsonl(rows):
    return "".join(json.dumps(row) + "\n" for row in rows)


def write_session(root: Path, session_id: str, rows, day="2026/09/17"):
    directory = root / day
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"rollout-2026-09-17T09-10-35-{session_id}.jsonl"
    path.write_text(jsonl(rows), encoding="utf-8")
    return path


def token_count(input_tokens, cached_input_tokens, output_tokens):
    return {
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {
                "total_token_usage": {
                    "input_tokens": input_tokens,
                    "cached_input_tokens": cached_input_tokens,
                    "output_tokens": output_tokens,
                }
            },
        },
    }


def exec_meta(session_id):
    row = session_meta(session_id)
    row["payload"].update(originator="codex_exec", cwd="/fake")
    return row


MISSING = object()


def legacy_user(text="Frage", **overrides):
    """Benutzereingabe im aelteren Format (CLI bis 0.146)."""
    payload = {"type": "user_message", "message": text, "images": []}
    if text is MISSING:
        del payload["message"]
    return {"type": "event_msg", "payload": payload} | overrides


def legacy_assistant(text="Antwort", phase=MISSING):
    """Assistent ohne ordinal; ``phase`` fehlt ohne Angabe."""
    payload = {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": text}],
    }
    if phase is not MISSING:
        payload["phase"] = phase
    return {"type": "response_item", "payload": payload}


def legacy_event(kind):
    """Turnereignis wie ``task_complete`` oder ``turn_aborted``."""
    return {"type": "event_msg", "payload": {"type": kind}}
