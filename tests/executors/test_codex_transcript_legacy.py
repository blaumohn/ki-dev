"""Aelteres Codex-Rolloutformat ohne ordinal (CLI bis 0.146)."""

import pytest

from ki_dev.adapter.executors import codex_transcript
from ki_dev.adapter.executors.codex_transcript_legacy import (
    SKIPPED_KEY,
)
from ki_dev.adapter.executors.session_transcript import TranscriptError
from tests.codex_session_fixtures import (
    MISSING,
    SECRET,
    dialog,
    jsonl,
    legacy_assistant,
    legacy_event,
    legacy_user,
    noise,
    session_meta,
)

SID = "0199aaaa-bbbb-cccc-dddd-eeeeffff0001"


def extract(rows):
    return codex_transcript.transcript_from_bytes(
        SID, jsonl(rows).encode("utf-8")
    )


def problems_of(rows) -> str:
    with pytest.raises(TranscriptError) as caught:
        extract(rows)
    return "\n".join(caught.value.problems)


def summary(transcript):
    return [
        (m.position, m.ordinal, m.role, m.text, m.source_line)
        for m in transcript.messages
    ]


def test_legacy_phases_keep_inputs_and_final_answers_in_file_order():
    rows = [
        session_meta(SID),
        legacy_user("Frage 1"),
        legacy_assistant("Zwischenstand", phase="commentary"),
        *noise(),
        legacy_assistant("Antwort 1", phase="final_answer"),
        legacy_event("task_complete"),
        legacy_user("Frage 2"),
        legacy_assistant("Antwort 2", phase="final_answer"),
    ]
    transcript = extract(rows)
    assert summary(transcript) == [
        (1, None, "user", "Frage 1", 2),
        (2, None, "assistant", "Antwort 1", 7),
        (3, None, "user", "Frage 2", 9),
        (4, None, "assistant", "Antwort 2", 10),
    ]
    assert transcript.parser_version != "codex-dialog-2"
    assert transcript.parser_version == "codex-legacy-1"
    assert transcript.model_usage is None
    assert transcript.started_at == "2026-09-17T09:10:35Z"
    assert transcript.diagnostics[SKIPPED_KEY] == 0


def test_without_phase_only_the_last_answer_of_each_turn_counts():
    rows = [
        legacy_user("F1"),
        legacy_assistant("a1"),
        legacy_assistant("a2"),
        legacy_user("F2"),
        legacy_assistant("b1"),
        legacy_assistant("b2"),
        legacy_event("task_complete"),
        legacy_assistant("c1"),
        legacy_assistant("c2"),
        legacy_event("turn_aborted"),
        legacy_user("F3"),
        legacy_assistant("d1"),
        legacy_assistant("d2"),
    ]
    transcript = extract(rows)
    assert [(m.role, m.text) for m in transcript.messages] == [
        ("user", "F1"),
        ("assistant", "a2"),
        ("user", "F2"),
        ("assistant", "b2"),
        ("assistant", "c2"),
        ("user", "F3"),
        ("assistant", "d2"),
    ]
    assert transcript.diagnostics[SKIPPED_KEY] == 4


def test_single_answer_without_phase_is_kept():
    rows = [legacy_user(), legacy_assistant("einzig")]
    transcript = extract(rows)
    assert [m.text for m in transcript.messages] == ["Frage", "einzig"]
    assert transcript.diagnostics[SKIPPED_KEY] == 0


def test_response_item_with_role_user_is_not_a_user_message():
    context = {
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": "<env/>"}],
        },
    }
    rows = [context, legacy_user("Frage"), legacy_assistant()]
    transcript = extract(rows)
    assert [(m.role, m.text) for m in transcript.messages] == [
        ("user", "Frage"),
        ("assistant", "Antwort"),
    ]


def test_inputs_without_answer_give_user_only_transcript():
    rows = [legacy_user("F1"), legacy_event("turn_aborted")]
    rows += [legacy_user("F2")]
    transcript = extract(rows)
    assert [m.role for m in transcript.messages] == ["user", "user"]
    assert transcript.diagnostics["assistant_messages"] == 0


def test_current_format_keeps_parser_version_and_messages():
    transcript = extract(noise() + dialog(2))
    assert transcript.parser_version == "codex-dialog-2"
    assert SKIPPED_KEY not in transcript.diagnostics
    assert [
        (m.ordinal, m.position, m.role, m.text)
        for m in transcript.messages
    ] == [
        (1, 1, "user", "Frage 0"),
        (2, 2, "assistant", "Antwort 0"),
        (3, 3, "user", "Frage 1"),
        (4, 4, "assistant", "Antwort 1"),
    ]


def test_ordinal_missing_on_some_message_lines_stays_t3():
    rows = dialog(2)
    del rows[1]["ordinal"]
    text = problems_of(rows)
    assert "T3" in text and "Zeile 2 ordinal" in text


def test_ordinal_on_any_other_line_selects_current_format():
    marker = {"type": "turn_context", "ordinal": 1, "payload": {}}
    answer = legacy_assistant(phase="final_answer")
    rows = [marker, legacy_user(), answer]
    text = problems_of(rows)
    assert "T3" in text and "Zeile 3 ordinal" in text


def test_current_format_answer_without_phase_stays_t5():
    rows = dialog(1)
    del rows[1]["payload"]["phase"]
    text = problems_of(rows)
    assert "T5" in text and "Zeile 2 payload.phase" in text


@pytest.mark.parametrize("phase", [SECRET, None, 7])
def test_legacy_unknown_phase_is_t5(phase):
    rows = [legacy_user(), legacy_assistant(SECRET, phase=phase)]
    text = problems_of(rows)
    assert "T5" in text and "Zeile 2 payload.phase" in text
    assert SECRET not in text


@pytest.mark.parametrize("message", [MISSING, None, [SECRET], 7])
def test_legacy_user_message_without_string_text_is_t5(message):
    rows = [legacy_user(message), legacy_assistant(SECRET)]
    text = problems_of(rows)
    assert "T5" in text and "Zeile 1 payload.message" in text
    assert SECRET not in text


@pytest.mark.parametrize("message", ["", "  \n"])
def test_legacy_empty_user_text_is_t6(message):
    rows = [legacy_user(message), legacy_assistant(SECRET)]
    text = problems_of(rows)
    assert "T6" in text and "Zeile 1" in text
    assert SECRET not in text


def test_legacy_errors_name_only_code_line_path_and_counts():
    rows = [legacy_user(SECRET)] + [
        legacy_assistant(SECRET, phase=SECRET) for _ in range(12)
    ]
    rows += [legacy_user({"text": SECRET})]
    text = problems_of(rows)
    assert "T5" in text and "(13x)" in text
    assert "3 weitere ausgelassen" in text
    assert SECRET not in text


def test_legacy_file_without_dialog_is_t0():
    text = problems_of([session_meta(SID), *noise()])
    assert "T0" in text
