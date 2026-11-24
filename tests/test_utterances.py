"""Äußerungen des Menschen aus erfundenen Snapshots."""

from __future__ import annotations

from string import Template

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.flow.templates import SHIPPED, text
from ki_dev.runner.turns import declared_turns
from ki_dev.utterance_pasted import MARKER
from ki_dev.utterances import (
    FLOW,
    PASTED,
    UtteranceError,
    is_machine,
    read_utterances,
)
from tests.utterance_fixtures import write_snapshot

SID_A = "aaaa1111-0000-4000-8000-000000000001"
SID_B = "bbbb2222-0000-4000-8000-000000000002"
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


def handoff_templates():
    """Vorlagen, mit denen die mitgelieferten Abläufe Übergaben
    beginnen, unabhängig von der Auswahlregel des Moduls bestimmt;
    dazu die generierten Aufträge älterer Läufe."""
    found = {("implement", "work"), ("implement", "review")}
    for resource in SHIPPED.iterdir():
        if not resource.name.endswith(".toml"):
            continue
        flow = load_flow(resource.name.removesuffix(".toml"))
        found |= {
            (flow.templates, t.template) for t in declared_turns(flow)
        }
        found |= {
            (flow.templates, op.template)
            for state in flow.states.values()
            for op in state.operations
            if op.template is not None
        }
    return sorted(found)


class AnyValue(dict):
    """Jeder Platzhalter erhält einen gültigen Wert (Runde ist eine
    Zahl)."""

    def __missing__(self, key):
        return "1"


@pytest.mark.parametrize("flow, name", handoff_templates())
def test_every_handoff_template_is_a_machine_start(flow, name):
    handoff = Template(text(flow, name)).substitute(AnyValue())
    assert is_machine(handoff)
    assert is_machine("\n  " + handoff)


def test_handoff_templates_cover_all_roles():
    names = {name for _, name in handoff_templates()}
    assert {"role-implement", "review-map", "again-graph"} <= names


@pytest.mark.parametrize(
    "message",
    [
        OWN,
        "schritt: implement ist zu gross",
        "Empfänger sind wir alle",
        "Bauauftrag fuer morgen",
    ],
)
def test_own_text_is_not_a_machine_start(message):
    assert not is_machine(message)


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
        ],
    )
    write_snapshot(
        tmp_path,
        "261102T09_claude_bbbb2222-bd25fd8f.jsonl",
        SID_B,
        [OWN, f"{OWN} und noch ein zweiter gedanke dazu"],
        start="2026-11-02T09:00:00+00:00",
    )
    tallies = read_utterances(tmp_path).tallies()
    raw = tallies.pop("raw")
    assert raw.count == sum(
        tallies[name].count
        for name in ("utterances", FLOW, "duplicate")
    )
    assert (tallies[PASTED].count, tallies["wrapper"].count) == (2, 1)
    total = sum(tally.chars for tally in tallies.values())
    assert abs(total - raw.chars) <= raw.chars / 100
    # Genau: nur die Platzhalter […] kommen hinzu.
    assert total - len(MARKER) * tallies[PASTED].count == raw.chars
