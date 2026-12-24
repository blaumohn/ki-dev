"""Geplante Weckrufe (/loop) im Claude-Transkript."""

import pytest

from ki_dev.adapter.executors.transcript import read_session_transcript
from tests.claude_session_fixtures import (
    SESSION,
    chain,
    extract,
    human,
    problems_of,
    reply,
    write_session,
)
from tests.codex_session_fixtures import SECRET

LOOP_TEXT = f"<command-name>/loop</command-name>{SECRET}"


def scheduled_prompt(text=LOOP_TEXT):
    """Weckruf, wie Claude-CLI 2.1.357 ihn schreibt (erfunden)."""
    return {
        "type": "user",
        "userType": "external",
        "turnOrigin": "scheduled",
        "wakeupSource": "loop_wakeup",
        "scheduledTaskId": "aufgabe-1",
        "scheduledFireId": "weckruf-1",
        "message": {"role": "user", "content": text},
    }


TEXT_BLOCK = {"type": "text", "text": SECRET}


def _texts(transcript):
    return [m.text for m in transcript.messages]


@pytest.fixture
def sessions_env(tmp_path, monkeypatch):
    monkeypatch.setenv("KI_DEV_CLAUDE_SESSIONS_DIR", str(tmp_path))
    return tmp_path


def test_session_file_with_scheduled_prompt_is_read(sessions_env):
    rows = chain(
        [human(), reply(), scheduled_prompt(), reply("Geweckt")]
    )
    write_session(sessions_env, SESSION, rows)
    transcript = read_session_transcript("claude", SESSION)
    assert _texts(transcript) == ["Frage", "Antwort", "Geweckt"]
    assert transcript.diagnostics["scheduled_prompts_excluded"] == 1


def test_older_meta_wakeup_stays_excluded():
    older = scheduled_prompt() | {"isMeta": True}
    older["promptSource"] = "system"
    del older["turnOrigin"], older["scheduledTaskId"]
    rows = chain([human(), reply(), older, reply("Weiter")])
    transcript = extract(rows)
    assert _texts(transcript) == ["Frage", "Antwort", "Weiter"]
    assert transcript.diagnostics["sidechain_or_meta_excluded"] == 1
    assert "scheduled_prompts_excluded" not in transcript.diagnostics


def test_scheduled_turn_without_task_id_is_an_error():
    entry = scheduled_prompt()
    del entry["scheduledTaskId"]
    text = problems_of(chain([human(), reply(), entry, reply()]))
    assert "Zeile 3" in text
    assert "ohne belegte menschliche Herkunft" in text
    assert SECRET not in text


@pytest.mark.parametrize(
    "override",
    [
        {"scheduledTaskId": ""},
        {"scheduledTaskId": 7},
        {"turnOrigin": "human"},
        {"origin": {"kind": "task-notification"}},
        {"promptSource": "system"},
        {"message": {"role": "user", "content": [TEXT_BLOCK]}},
    ],
)
def test_scheduled_prompt_needs_its_complete_form(override):
    entry = scheduled_prompt() | override
    text = problems_of(chain([human(), reply(), entry, reply()]))
    assert "Zeile 3" in text
    assert SECRET not in text
