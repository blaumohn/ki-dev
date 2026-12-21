import copy
import hashlib
import json
from pathlib import Path

import pytest

from ki_dev.adapter.executors import claude_transcript
from ki_dev.adapter.executors.claude_sessions import (
    find_claude_sessions,
    resolve_claude_sessions_dir,
)
from ki_dev.adapter.executors.session_parts import SessionPartsError
from ki_dev.adapter.executors.session_transcript import (
    TranscriptError,
    TranscriptRequestError,
    require_started_at,
)
from ki_dev.adapter.executors.transcript import (
    read_session_parts,
    read_session_transcript,
    validate_session_request,
)
from tests.claude_session_fixtures import (
    SESSION,
    chain,
    compacted_dialog,
    dialog,
    extract,
    human,
    jsonl,
    problems_of,
    queued,
    reply,
    tool_result,
    write_session,
)
from tests.codex_session_fixtures import SECRET


def test_extracts_human_inputs_and_final_texts_without_ordinals():
    transcript = extract(dialog(2))
    assert [
        (m.position, m.ordinal, m.role, m.text, m.source_line)
        for m in transcript.messages
    ] == [
        (1, None, "user", "Frage 0", 1),
        (2, None, "assistant", "Antwort 0", 2),
        (3, None, "user", "Frage 1", 3),
        (4, None, "assistant", "Antwort 1", 4),
    ]
    assert transcript.agent == "claude"
    assert (
        transcript.messages[0].timestamp == "2026-10-05T10:00:01.000Z"
    )


def test_session_times_come_from_the_session_records():
    transcript = extract(dialog(2))
    assert transcript.started_at == "2026-10-05T10:00:01.000Z"
    assert transcript.last_activity_at == "2026-10-05T10:00:04.000Z"
    assert require_started_at(transcript).year == 2026


def test_digest_is_over_the_exact_bytes():
    data = jsonl(dialog(1)).encode("utf-8")
    transcript = claude_transcript.transcript_from_bytes(SESSION, data)
    assert transcript.source_digest == hashlib.sha256(data).hexdigest()


def test_repeated_roles_and_open_input_are_kept_and_counted():
    rows = chain(
        [human("a"), human("b"), reply("c"), reply("d"), human("e")]
    )
    transcript = extract(rows)
    assert [m.role for m in transcript.messages] == [
        "user",
        "user",
        "assistant",
        "assistant",
        "user",
    ]
    diagnostics = transcript.diagnostics
    assert (
        diagnostics["human_inputs_without_final_before_next_input"] == 1
    )
    assert diagnostics["human_input_pending_at_eof"] == 1
    assert diagnostics["T2_count_mismatch"] == 1
    assert diagnostics["T4_role_breaks"] > 0


def test_invalid_json_is_an_error_with_line_only():
    text = problems_of(jsonl(dialog(1)) + f"{{{SECRET}\n")
    assert "Zeile 3: ungueltiges JSON" in text
    assert SECRET not in text


def test_invalid_field_names_path_and_rule_only():
    rows = dialog(1)
    rows[1]["message"]["stop_reason"] = 7
    text = problems_of(rows)
    assert "message.stop_reason (type)" in text


def test_missing_field_is_named():
    rows = dialog(1)
    del rows[0]["sessionId"]
    assert "fehlt: sessionId" in problems_of(rows)


def test_missing_timestamps_stay_missing():
    rows = dialog(1)
    for row in rows:
        del row["timestamp"]
    transcript = extract(rows)
    assert [m.timestamp for m in transcript.messages] == [None, None]
    assert transcript.started_at is None
    assert transcript.last_activity_at is None
    assert transcript.diagnostics["records_without_timestamp"] == 2
    with pytest.raises(TranscriptError, match="started_at fehlt"):
        require_started_at(transcript)


def test_partly_missing_timestamps_use_only_present_values():
    rows = dialog(2)
    del rows[0]["timestamp"]
    del rows[3]["timestamp"]
    transcript = extract(rows)
    assert transcript.messages[0].timestamp is None
    assert transcript.started_at == "2026-10-05T10:00:02.000Z"
    assert transcript.last_activity_at == "2026-10-05T10:00:03.000Z"


def test_invalid_timestamp_is_an_error_not_missing():
    rows = dialog(1)
    rows[1]["timestamp"] = SECRET
    text = problems_of(rows)
    assert "Zeile 2" in text and "timestamp" in text
    assert SECRET not in text


def test_empty_transcript_is_an_error():
    assert "keine Transkriptbeitraege" in problems_of(
        chain([tool_result()])
    )
    assert "keine Transkriptbeitraege" in problems_of("")


def test_broken_lineage_and_mixed_sessions_are_errors():
    rows = dialog(1)
    rows[1]["parentUuid"] = "unbekannt"
    assert "parentUuid" in problems_of(rows)
    rows = dialog(1)
    rows[1]["sessionId"] = "andere"
    assert "sessionId passt nicht" in problems_of(rows)


def _dialog_texts(transcript):
    return [
        (m.role, m.text, m.source_line) for m in transcript.messages
    ]


def test_verbatim_repeat_of_a_record_is_skipped_and_counted():
    rows = dialog(2)
    transcript = extract(rows + [copy.deepcopy(rows[1])])
    assert _dialog_texts(transcript) == _dialog_texts(extract(rows))
    assert transcript.messages[1].source_line == 2
    assert transcript.diagnostics["repeated_uuid_records_skipped"] == 1


def test_repeat_with_other_parent_and_zeroed_usage_is_skipped():
    rows = dialog(2)
    usage = {"input_tokens": 5, "output_tokens": 7}
    rows[1]["message"]["usage"] = usage
    repeat = copy.deepcopy(rows[1])
    repeat["parentUuid"] = "u3"
    repeat["message"]["usage"] = dict.fromkeys(usage, 0)
    transcript = extract(rows + [repeat])
    assert _dialog_texts(transcript) == _dialog_texts(extract(rows))
    assert transcript.diagnostics["repeated_uuid_records_skipped"] == 1
    assert transcript.diagnostics["branch_points"] == 0


def test_repeat_with_other_text_is_a_duplicate_uuid_error():
    rows = dialog(2)
    repeat = copy.deepcopy(rows[1])
    repeat["message"]["content"][0]["text"] = SECRET
    text = problems_of(rows + [repeat])
    assert "Zeile 5" in text and "doppelte uuid" in text
    assert SECRET not in text


def test_repeats_with_slug_after_compaction_are_skipped():
    transcript = extract(compacted_dialog())
    plain = extract(dialog(2))
    assert _dialog_texts(transcript) == _dialog_texts(plain)
    assert transcript.diagnostics["repeated_uuid_records_skipped"] == 3


def test_repeat_with_slug_and_other_text_is_a_duplicate_uuid_error():
    rows = compacted_dialog()
    rows[8]["message"]["content"][0]["text"] = SECRET
    assert problems_of(rows) == "Zeile 9: doppelte uuid"


def test_session_without_repeat_has_no_repeat_counter():
    diagnostics = extract(dialog(2)).diagnostics
    assert "repeated_uuid_records_skipped" not in diagnostics


def test_session_must_match_the_requested_id():
    rows = dialog(1)
    for row in rows:
        row["sessionId"] = SECRET
    text = problems_of(rows)
    assert "Zeile 1: sessionId passt nicht" in text
    assert SECRET not in text
    assert len(extract(dialog(1)).messages) == 2


def test_sentinel_stays_out_of_every_problem_string():
    cases = [
        chain([human(SECRET, promptSource=SECRET), reply(SECRET)]),
        chain([human(), reply(SECRET, stop_reason=SECRET)]),
        jsonl(dialog(1)) + SECRET,
    ]
    for case in cases:
        with pytest.raises(TranscriptError) as caught:
            extract(case)
        assert SECRET not in "".join(caught.value.problems)
        assert SECRET not in repr(caught.value)


# --- Verzeichniskonfiguration, Suche und Digest-Konsistenz ---


def test_sessions_dir_precedence():
    home = Path("/h")
    explicit = {"KI_DEV_CLAUDE_SESSIONS_DIR": "/projekte"}
    assert resolve_claude_sessions_dir(explicit, home) == Path(
        "/projekte"
    )
    assert resolve_claude_sessions_dir({}, home) == Path(
        "/h/.claude/projects"
    )


@pytest.mark.parametrize("value", ["", "  "])
def test_empty_explicit_value_is_an_error_not_a_fallback(value):
    with pytest.raises(ValueError, match="gesetzt, aber leer"):
        resolve_claude_sessions_dir(
            {"KI_DEV_CLAUDE_SESSIONS_DIR": value}, Path("/h")
        )


@pytest.mark.parametrize("session_id", ["", "../x", "a/b", "a*", "a.b"])
def test_invalid_ids_are_request_errors(session_id):
    with pytest.raises(TranscriptRequestError):
        validate_session_request("claude", session_id)


@pytest.fixture
def sessions_env(tmp_path, monkeypatch):
    monkeypatch.setenv("KI_DEV_CLAUDE_SESSIONS_DIR", str(tmp_path))
    return tmp_path


def test_read_session_transcript_reads_the_configured_dir(sessions_env):
    write_session(sessions_env, SESSION, dialog(1))
    transcript = read_session_transcript("claude", SESSION)
    assert transcript.session_id == SESSION
    assert len(transcript.messages) == 2


def test_session_file_compacted_in_a_peer_turn_is_read(sessions_env):
    rows = compacted_dialog()
    rows[5]["turnOrigin"] = "peer"
    write_session(sessions_env, SESSION, rows)
    transcript = read_session_transcript("claude", SESSION)
    plain = extract(dialog(2))
    assert _dialog_texts(transcript) == _dialog_texts(plain)
    assert transcript.diagnostics["compact_summaries_excluded"] == 1


def test_default_dir_is_home_claude_projects(tmp_path, monkeypatch):
    monkeypatch.delenv("KI_DEV_CLAUDE_SESSIONS_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    write_session(tmp_path / ".claude" / "projects", SESSION, dialog(1))
    assert len(read_session_transcript("claude", SESSION).messages) == 2


def test_missing_session_is_error_and_two_folders_are_parts(
    sessions_env,
):
    with pytest.raises(TranscriptError, match="nicht gefunden"):
        read_session_transcript("claude", SESSION)
    write_session(sessions_env, SESSION, dialog(1), project="b")
    write_session(sessions_env, SESSION, dialog(1), project="a")
    assert len(find_claude_sessions(sessions_env, SESSION)) == 2
    with pytest.raises(SessionPartsError, match="2 Teilen") as caught:
        read_session_transcript("claude", SESSION)
    assert caught.value.count == 2
    parts = read_session_parts("claude", SESSION)
    # Gleiche Rohzeiten: der Ordnername entscheidet.
    assert [(t.project, n) for t, n in parts] == [("a", 1), ("b", 2)]


def test_config_errors_become_clean_transcript_errors(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("KI_DEV_CLAUDE_SESSIONS_DIR", "")
    with pytest.raises(TranscriptError, match="gesetzt, aber leer"):
        read_session_transcript("claude", SESSION)
    monkeypatch.setenv(
        "KI_DEV_CLAUDE_SESSIONS_DIR", str(tmp_path / "x")
    )
    with pytest.raises(TranscriptError, match="existiert nicht"):
        read_session_transcript("claude", SESSION)


def test_growing_session_is_read_as_one_consistent_state(sessions_env):
    path = write_session(sessions_env, SESSION, dialog(1))
    first = read_session_transcript("claude", SESSION)
    first_bytes = path.read_bytes()
    more = chain([human("nach"), reply("trag")], start_second=10)
    more[0]["uuid"], more[0]["parentUuid"] = "u9", "u2"
    more[1]["uuid"], more[1]["parentUuid"] = "u10", "u9"
    path.write_text(path.read_text() + jsonl(more))
    second = read_session_transcript("claude", SESSION)
    assert (
        first.source_digest == hashlib.sha256(first_bytes).hexdigest()
    )
    assert (
        second.source_digest
        == hashlib.sha256(path.read_bytes()).hexdigest()
    )
    assert (len(first.messages), len(second.messages)) == (2, 4)
    path.write_text(path.read_text() + json.dumps(human())[:-4])
    with pytest.raises(TranscriptError, match="evtl. unvollstaendig"):
        read_session_transcript("claude", SESSION)


def test_queued_human_prompts_are_user_inputs_in_place():
    rows = chain([human("Frage"), queued("Nachtrag"), reply("Antwort")])
    transcript = extract(rows)
    assert [
        (m.role, m.text, m.source_line) for m in transcript.messages
    ] == [
        ("user", "Frage", 1),
        ("user", "Nachtrag", 2),
        ("assistant", "Antwort", 3),
    ]
    assert transcript.messages[1].timestamp == rows[1]["timestamp"]
    assert transcript.diagnostics["queued_human_prompts"] == 1
    assert transcript.parser_version == "claude-dialog-3"


@pytest.mark.parametrize(
    ("kind", "mode"),
    [("task-notification", "task-notification"), ("human", "bash")],
)
def test_other_queued_commands_are_only_counted(kind, mode):
    rows = chain([human(), queued(SECRET, kind, mode), reply()])
    transcript = extract(rows)
    assert [m.role for m in transcript.messages] == [
        "user",
        "assistant",
    ]
    assert transcript.diagnostics["queued_commands_excluded"] == 1


def test_other_attachments_stay_ignored():
    note = {"type": "attachment", "attachment": {"type": "date"}}
    transcript = extract(chain([human(), note, reply()]))
    assert len(transcript.messages) == 2


def test_queued_prompt_of_another_session_is_an_error():
    rows = chain([human(), queued(SECRET), reply()])
    rows[1]["sessionId"] = "fremd"
    problems = problems_of(rows)
    assert "Zeile 2: sessionId passt nicht" in problems
    assert SECRET not in problems


def test_queued_prompt_without_prompt_names_only_the_field():
    rows = chain([human(), queued(), reply()])
    del rows[1]["attachment"]["prompt"]
    assert "Zeile 2: ungueltiges Feld attachment (fehlt: prompt)" in (
        problems_of(rows)
    )
