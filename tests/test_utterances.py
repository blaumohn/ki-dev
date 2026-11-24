"""Äußerungen des Menschen aus erfundenen Snapshots."""

from __future__ import annotations

import json

import pytest

from ki_dev.utterance_pasted import MARKER
from ki_dev.utterances import (
    AUTOMATIC,
    FLOW,
    PASTED,
    UNREADABLE,
    Message,
    UtteranceError,
    build_corpus,
    read_utterances,
    summary_line,
)
from tests.utterance_fixtures import write_snapshot

SID_A = "aaaa1111-0000-4000-8000-000000000001"
SID_B = "bbbb2222-0000-4000-8000-000000000002"
SID_C = "cccc3333-0000-4000-8000-000000000003"
OWN = (
    "ich moechte dass der lauf nach der dritten runde anhaelt und "
    "der mensch entscheidet, nicht der agent"
)


def by_id(corpus):
    return {u.id: u for u in corpus.utterances}


def rejected(corpus, reason):
    return [
        (r.id, r.text) for r in corpus.rejected if r.reason == reason
    ]


def test_handoff_as_first_message_is_rejected_as_flow(tmp_path):
    handoff = "Schritt: implement\nBead: x-1\n\nSetze den Bead um."
    write_snapshot(
        tmp_path,
        "261101T10_claude_aaaa1111.jsonl",
        SID_A,
        [handoff, OWN],
    )
    corpus = read_utterances(tmp_path)
    assert rejected(corpus, FLOW) == [("261101T10_aaaa1111#1", handoff)]
    assert list(by_id(corpus)) == ["261101T10_aaaa1111#3"]
    assert by_id(corpus)["261101T10_aaaa1111#3"].text == OWN


def test_pasted_paragraphs_are_replaced_by_a_marker(tmp_path):
    fence = "```\nTraceback (most recent call last):\n\n  x\n```"
    quoted = "> Agent: Ich habe das so gelöst.\n> Zweite Zeile."
    mixed = "das sagt er:\n> nur eine zeile"
    message = f"{OWN}\n\n{fence}\n\n{quoted}\n\n{mixed}"
    write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [message]
    )
    corpus = read_utterances(tmp_path)
    utterance = corpus.utterances[0]
    assert utterance.text == f"{OWN}\n\n[…]\n\n[…]\n\n{mixed}"
    assert rejected(corpus, PASTED) == [
        ("261101T10_aaaa1111#1", fence),
        ("261101T10_aaaa1111#1", quoted),
    ]


def test_long_quote_is_pasted_short_quote_stays(tmp_path):
    long_quote = (
        "„" + "Der Agent schreibt einen langen Satz. " * 3 + "“"
    )
    short_quote = "„nur kurz zitiert“"
    message = f"{OWN}\n\n{long_quote}\n\n{short_quote}"
    write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [message]
    )
    corpus = read_utterances(tmp_path)
    assert corpus.utterances[0].text == f"{OWN}\n\n[…]\n\n{short_quote}"
    assert [t for _, t in rejected(corpus, PASTED)] == [long_quote]


def test_duplicate_over_two_sessions_keeps_the_earliest(tmp_path):
    write_snapshot(
        tmp_path,
        "261102T09_claude_bbbb2222.jsonl",
        SID_B,
        [OWN.replace(" ", "  \n", 2)],
        start="2026-11-02T09:00:00+00:00",
    )
    write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [OWN]
    )
    corpus = read_utterances(tmp_path)
    assert len(corpus.utterances) == 1
    kept = corpus.utterances[0]
    assert (kept.id, kept.session) == (
        "261101T10_aaaa1111#1",
        "aaaa1111",
    )
    assert kept.also_in == ("261102T09_bbbb2222#1",)
    assert corpus.duplicates.count == 1


def test_same_session_under_two_names_counts_once(tmp_path):
    for label in ("claude", "readme-dx"):
        write_snapshot(
            tmp_path, f"261101T10_{label}_aaaa1111.jsonl", SID_A, [OWN]
        )
    corpus = read_utterances(tmp_path)
    [kept] = corpus.utterances
    assert kept.id == "261101T10_aaaa1111#1"
    assert kept.file == "261101T10_claude_aaaa1111.jsonl"
    assert kept.also_in == ()
    assert corpus.duplicates.count == 1


def test_branch_file_keeps_its_suffix_in_the_id(tmp_path):
    write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [OWN]
    )
    write_snapshot(
        tmp_path,
        "261101T10_claude_aaaa1111-bd25fd8f.jsonl",
        SID_A,
        [OWN, "und dann bitte den zweiten teil"],
    )
    corpus = read_utterances(tmp_path)
    assert by_id(corpus)["261101T10_aaaa1111#1"].also_in == (
        "261101T10_aaaa1111-bd25fd8f#1",
    )
    branch = by_id(corpus)["261101T10_aaaa1111-bd25fd8f#3"]
    assert branch.session == "aaaa1111"
    assert branch.text == "und dann bitte den zweiten teil"


def test_pasted_content_wrapper_keeps_own_text(tmp_path):
    message = f'<pasted_content id="p1">\n{OWN}\n</pasted_content>'
    write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [message]
    )
    corpus = read_utterances(tmp_path)
    assert [u.text for u in corpus.utterances] == [f"\n{OWN}\n"]
    assert corpus.rejected == ()


def test_wrapped_handoff_is_still_flow(tmp_path):
    message = '<pasted_content id="p2">Schritt: review\nBead: x-1'
    write_snapshot(
        tmp_path,
        "261101T10_claude_aaaa1111.jsonl",
        SID_A,
        [message + "</pasted_content>"],
    )
    corpus = read_utterances(tmp_path)
    assert corpus.utterances == ()
    assert [r.reason for r in corpus.rejected] == [FLOW]


def test_same_id_with_different_text_is_an_error(tmp_path):
    write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [OWN]
    )
    write_snapshot(
        tmp_path, "261101T10_titel_aaaa1111.jsonl", SID_A, ["anders"]
    )
    with pytest.raises(UtteranceError, match="261101T10_aaaa1111#1"):
        read_utterances(tmp_path)


def test_file_name_without_session_is_an_error(tmp_path):
    write_snapshot(tmp_path, "umbenannt.jsonl", SID_A, [OWN])
    with pytest.raises(UtteranceError, match="umbenannt.jsonl"):
        read_utterances(tmp_path)


def test_missing_directory_is_an_error(tmp_path):
    with pytest.raises(UtteranceError, match="kein Ordner"):
        read_utterances(tmp_path / "fehlt")


def test_character_sum_matches_the_raw_sum(tmp_path):
    fence = "```\n" + "print('agent')\n" * 4 + "```"
    quote = "„" + "Der Agent schreibt einen langen Satz. " * 3 + "“"
    wrapped = f"<pasted_content id='p1'>\n{OWN}\n</pasted_content>"
    write_snapshot(
        tmp_path,
        "261101T10_claude_aaaa1111.jsonl",
        SID_A,
        [
            "Schritt: implement\nBead: x-1\n\nSetze den Bead um.",
            f"{OWN}\n\n{fence}\n\n{quote}\n\nund weiter so",
            wrapped,
            MARKER,
        ],
    )
    write_snapshot(
        tmp_path,
        "261102T09_claude_bbbb2222-bd25fd8f.jsonl",
        SID_B,
        [OWN, f"{OWN} und noch ein zweiter gedanke dazu"],
        start="2026-11-02T09:00:00+00:00",
    )
    write_snapshot(
        tmp_path, "261103T09_claude_cccc3333.jsonl", SID_C,
        [OWN, "automatisch"], start="2026-11-03T09:00:00+00:00",
        automatic=True,
    )
    tallies = read_utterances(tmp_path).tallies()
    raw = tallies.pop("raw")
    assert raw.count == sum(
        tallies[name].count
        for name in (
            "utterances", AUTOMATIC, FLOW, "duplicate", "empty",
            "superseded",
        )
    )
    assert tallies[AUTOMATIC].count == 2
    assert (tallies[PASTED].count, tallies["wrapper"].count) == (2, 1)
    total = sum(tally.chars for tally in tallies.values())
    assert abs(total - raw.chars) <= raw.chars / 100
    # Genau: nur die Platzhalter […] kommen hinzu.
    assert total - len(MARKER) * tallies[PASTED].count == raw.chars


def edit_lines(path, change):
    """Zeilen eines Snapshots als Dicts ändern und zurückschreiben."""
    lines = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    change(lines)
    path.write_text(
        "".join(json.dumps(line) + "\n" for line in lines),
        encoding="utf-8",
    )


def message(file, time):
    return Message(
        id=f"261101T10_{file}#1",
        session="aaaa1111",
        time=time,
        file=file,
        position=1,
        text=OWN,
        parser_version="t1",
    )


def test_calendar_invalid_time_is_an_error_with_file_and_id():
    messages = [
        message("a.jsonl", "2026-02-30T10:00:00+00:00"),
        message("b.jsonl", "2026-11-01T10:00:00+00:00"),
    ]
    with pytest.raises(UtteranceError) as caught:
        build_corpus(messages)
    assert "a.jsonl" in str(caught.value)
    assert "261101T10_a.jsonl#1" in str(caught.value)
    assert OWN not in str(caught.value)


def test_snapshot_with_invalid_date_is_unreadable_not_a_traceback(
    tmp_path,
):
    path = write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [OWN]
    )
    edit_lines(path, lambda lines: lines[1].update(
        timestamp="2026-02-30T10:00:00+00:00"
    ))
    corpus = read_utterances(tmp_path)
    assert corpus.utterances == ()
    [(name, text)] = rejected(corpus, UNREADABLE)
    assert name == path.name
    assert OWN not in text


def test_message_without_time_loses_against_one_with_time(tmp_path):
    first = write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [OWN]
    )
    write_snapshot(
        tmp_path,
        "261102T09_claude_bbbb2222.jsonl",
        SID_B,
        [OWN],
        start="2026-11-02T09:00:00+00:00",
    )
    edit_lines(first, lambda lines: lines[1].update(timestamp=None))
    [utterance] = read_utterances(tmp_path).utterances
    assert utterance.id == "261102T09_bbbb2222#1"
    assert utterance.also_in == ("261101T10_aaaa1111#1",)


def test_equal_time_decides_by_id(tmp_path):
    write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [OWN]
    )
    write_snapshot(
        tmp_path, "261101T10_claude_bbbb2222.jsonl", SID_B, [OWN]
    )
    [utterance] = read_utterances(tmp_path).utterances
    assert utterance.id == "261101T10_aaaa1111#1"


def test_only_whitespace_and_placeholders_is_empty(tmp_path):
    fence = "```\nx\n```"
    write_snapshot(
        tmp_path,
        "261101T10_claude_aaaa1111.jsonl",
        SID_A,
        [MARKER, fence, OWN],
    )
    corpus = read_utterances(tmp_path)
    assert [u.text for u in corpus.utterances] == [OWN]
    tallies = corpus.tallies()
    assert tallies["empty"].count == 2
    assert tallies["empty"].chars == 2 * len(MARKER)
    assert rejected(corpus, PASTED) == [("261101T10_aaaa1111#3", fence)]
    assert "empty 2 (" in summary_line(corpus)


def two_parser_versions(
    tmp_path, old="claude-dialog-1", new="claude-dialog-2"
):
    write_snapshot(
        tmp_path,
        "261101T10_claude_aaaa1111.jsonl",
        SID_A,
        [OWN, "nur die alte fassung"],
        parser_version=old,
    )
    write_snapshot(
        tmp_path,
        "261101T10_titel_aaaa1111.jsonl",
        SID_A,
        [f"{OWN} (neu geparst)"],
        parser_version=new,
    )


def test_higher_parser_number_supersedes_the_whole_other_file(tmp_path):
    two_parser_versions(tmp_path)
    corpus = read_utterances(tmp_path)
    texts = [u.text for u in corpus.utterances]
    assert texts == [f"{OWN} (neu geparst)"]
    tallies = corpus.tallies()
    # Beide Nachrichten und beide Antworten der alten Datei.
    assert tallies["superseded"].count == 2
    old_chars = len(OWN) + len("nur die alte fassung")
    assert tallies["superseded"].chars == old_chars
    assert tallies["raw"].count == 3
    assert "superseded 2 (" in summary_line(corpus)


def test_different_parser_kinds_still_collide(tmp_path):
    two_parser_versions(tmp_path, old="claude-dialog-1", new="codex-2")
    with pytest.raises(UtteranceError, match="261101T10_aaaa1111#1"):
        read_utterances(tmp_path)


def test_same_parser_number_still_collides(tmp_path):
    two_parser_versions(
        tmp_path, old="claude-dialog-2", new="claude-dialog-2"
    )
    with pytest.raises(UtteranceError, match="261101T10_aaaa1111#1"):
        read_utterances(tmp_path)


def test_snapshot_with_contract_violation_is_unreadable(tmp_path):
    good = write_snapshot(
        tmp_path, "261101T10_claude_aaaa1111.jsonl", SID_A, [OWN]
    )
    bad = write_snapshot(
        tmp_path, "261102T09_claude_bbbb2222.jsonl", SID_B, ["x", "y"]
    )
    edit_lines(bad, lambda lines: lines[2].update(position=9))
    corpus = read_utterances(tmp_path)
    assert good.exists()
    assert [u.text for u in corpus.utterances] == [OWN]
    [(name, message)] = rejected(corpus, UNREADABLE)
    assert name == bad.name
    assert corpus.unreadable().count == 1
    assert summary_line(corpus).endswith("unreadable 1 Dateien")
