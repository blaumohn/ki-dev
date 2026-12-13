"""Paket ``workflows/abflachung`` (ki-dev-ablauf-urq.12): Bestand und
Abschnitte erfundener Sitzungen."""

from __future__ import annotations

import json

import pytest

from ki_dev.handoff.package_functions import Context
from ki_dev.utterances import snapshot_messages
from tests.abflachung_fixtures import (
    AGENT,
    MARK,
    NAME,
    OWN,
    PARAMS,
    PREFIX,
    SHORTENED,
    classes,
    of,
    ops,
    read_jsonl,
    run_ops,
)


def test_inventory_keeps_both_roles_with_ids_of_utterances(tmp_path):
    messages = [("user", f"  {OWN}\n"), ("assistant", AGENT)]
    result = run_ops(tmp_path, messages)

    assert [
        (m["kennung"], m["rolle"], m["text"])
        for m in result["nachrichten"]
    ] == [
        (f"{PREFIX}#1", "user", f"  {OWN}\n"),
        (f"{PREFIX}#2", "assistant", AGENT),
    ]
    (user,) = snapshot_messages(tmp_path / NAME)
    assert user.id == result["nachrichten"][0]["kennung"]


def test_segments_cover_each_user_message_without_gaps(tmp_path):
    texts = [
        f"Zu deinem Vorschlag:\n{SHORTENED}\n\nZu lang, {MARK}.",
        f'```\ncode\n```\n<zitat a="1">frei</zitat>\n\n> {MARK}\n„x“ y',
        "```\noffen bis zum Ende",
    ]
    messages = [("assistant", AGENT)] + [
        ("user", text) for text in texts
    ]
    result = run_ops(tmp_path, messages)

    for position, text in enumerate(texts, start=2):
        parts = [
            s
            for s in result["abschnitte"]
            if s["nachricht"] == f"{PREFIX}#{position}"
        ]
        ends = [s["bis"] for s in parts]
        assert [s["von"] for s in parts] == [0, *ends[:-1]]
        assert "".join(text[s["von"] : s["bis"]] for s in parts) == text


def test_shortened_rewrapped_agent_paragraph_is_foreign(tmp_path):
    message = f"Zu deinem Vorschlag:\n{SHORTENED}\n\nZu lang, {MARK}."
    result = run_ops(
        tmp_path, [("assistant", AGENT), ("user", message)]
    )

    assert of(result, 2) == [
        ("Zu deinem Vorschlag:\n", "eigen", 1, None, None),
        (SHORTENED[:-1], "fremdprosa", 2, f"{PREFIX}#1", None),
        (f".\n\nZu lang, {MARK}.", "eigen", 1, None, None),
    ]


@pytest.mark.parametrize(
    "message",
    [
        # Zwei Kürzungen, dazwischen weniger als shingle_words Wörter.
        "Der Planer liest zuerst den Auftrag, danach prüft Frage gegen "
        "die am Ende eine kurze Liste der Schritte, die der Umsetzer "
        "ohne Rückfrage ausführen kann.",
        # Ein eingefügtes Wort.
        "Der Planer liest zuerst den Auftrag, danach prüft er "
        "sorgfältig jede offene Frage gegen die Leitlinie und schreibt "
        "am Ende eine kurze Liste.",
    ],
)
def test_gap_words_of_a_chain_are_foreign(tmp_path, message):
    result = run_ops(
        tmp_path, [("assistant", AGENT), ("user", message)]
    )

    assert of(result, 2) == [
        (message, "fremdprosa", 2, f"{PREFIX}#1", None)
    ]


def test_quote_of_own_earlier_message_is_self_quote(tmp_path):
    quoted = "> " + OWN.replace(", solange", "\n> solange")
    result = run_ops(
        tmp_path,
        [
            ("user", OWN),
            ("assistant", "ok"),
            ("user", f"Wie gesagt:\n\n{quoted}"),
        ],
    )

    assert of(result, 3)[-1] == (
        quoted,
        "eigen",
        2,
        f"{PREFIX}#1",
        "selbstzitat",
    )
    assert result["bericht"]["selbstzitate"] == {
        "anzahl": 1,
        "zeichen": len(quoted),
    }


@pytest.mark.parametrize(
    "marked",
    [
        f'<pasted_content id="7">Nie gesehen, {MARK}.</pasted_content>',
        f'<zitat von="b">Nie gesehen, {MARK}.</zitat>',
        f"> Nie gesehen, {MARK}.",
        f"„Nie gesehen und trotzdem lang genug, damit der {MARK} "
        "hier als Zitat und nicht als Hervorhebung gilt.“",
        f'"Nie gesehen und trotzdem lang genug, damit der {MARK} '
        'hier als Zitat und nicht als Hervorhebung gilt."',
    ],
)
def test_wrapper_or_quote_mark_without_hit_is_unclear(tmp_path, marked):
    result = run_ops(
        tmp_path,
        [
            ("assistant", AGENT),
            ("user", f"Davor.\n\n{marked}\n\nDanach."),
        ],
    )

    found = classes(result, 2)
    assert ("unklar", None) in found
    assert found[0] == found[-1] == ("eigen", None)


def test_closed_fence_is_technical_and_open_fence_leaves_rest_unclear(
    tmp_path,
):
    fence = f"~~~ py\nprint('{MARK}')\n~~~\n"
    result = run_ops(
        tmp_path,
        [
            ("user", f"Sieh:\n{fence}Danach eigen."),
            ("user", f"Sieh:\n```\nprint(1)\n\nDanach {MARK}."),
        ],
    )

    assert of(result, 1)[1] == (fence, "technik", 1, None, None)
    assert of(result, 1)[2][1] == "eigen"
    assert of(result, 2)[1] == (
        f"```\nprint(1)\n\nDanach {MARK}.",
        "unklar",
        1,
        None,
        None,
    )
    assert result["bericht"]["marken"]["zaun"] == 1
    assert result["bericht"]["marken"]["zaun_offen"] == 1


@pytest.mark.parametrize(
    ("count", "found"),
    [
        (17, ("eigen", None)),
        (18, ("fremdprosa", f"{PREFIX}#1")),
    ],
)
def test_plain_text_needs_min_words(tmp_path, count, found):
    words = AGENT.split()[:count]
    result = run_ops(
        tmp_path,
        [
            ("assistant", AGENT),
            ("user", " ".join(words) + " Quark Hafer"),
        ],
    )

    assert found in classes(result, 2)
    assert len(classes(result, 2)) == (1 if found[0] == "eigen" else 2)


@pytest.mark.parametrize(
    ("quote", "found"),
    [
        ("„laufzeit sinkt deutlich“", ("fremdprosa", f"{PREFIX}#1")),
        ("„Durchlaufzeit sinkt deutl“", ("fremdprosa", f"{PREFIX}#1")),
        ('"sinkt deutlich"', ("eigen", None)),
    ],
)
def test_short_quote_needs_quote_min_words(tmp_path, quote, found):
    result = run_ops(
        tmp_path,
        [
            ("assistant", AGENT),
            ("user", f"Du sagst {quote}, {MARK}."),
        ],
    )

    if found[0] == "eigen":
        assert classes(result, 2) == [found]
    else:
        assert of(result, 2)[1] == (
            quote,
            *found[:1],
            2,
            found[1],
            None,
        )


def test_short_quote_without_source_stays_own_and_is_counted(tmp_path):
    result = run_ops(
        tmp_path,
        [
            ("assistant", "ok"),
            ("user", f"Du sagst „laufzeit sinkt deutlich“, {MARK}."),
        ],
    )

    assert classes(result, 2) == [("eigen", None)]
    marks = result["bericht"]["marken"]
    assert marks["anfuehrung_kurz"] == 1
    assert marks["anfuehrung_kurz_ohne_treffer"] == 1


def test_source_not_older_than_message_is_no_hit(tmp_path):
    result = run_ops(
        tmp_path,
        [
            (
                "user",
                f"Du sagst „sinkt deutlich, sagt“ und {SHORTENED}",
            ),
            ("assistant", AGENT),
        ],
    )

    assert classes(result, 1) == [("eigen", None)]


def test_tags_with_attributes_at_start_and_end_are_closed(tmp_path):
    wrapper = '<pasted_content id="3">'
    closing = '</pasted_content id="3">'
    result = run_ops(
        tmp_path,
        [
            ("assistant", AGENT),
            (
                "user",
                f'{wrapper}{SHORTENED}{closing}\n<zitat q="1">Nie '
                f'gesehen.</zitat q="1">\nEigen, {MARK}.',
            ),
        ],
    )

    assert of(result, 2) == [
        (wrapper, "technik", 1, None, None),
        (SHORTENED, "fremdprosa", 2, f"{PREFIX}#1", None),
        (closing, "technik", 1, None, None),
        ("\n", "eigen", 1, None, None),
        ('<zitat q="1">', "technik", 1, None, None),
        ("Nie gesehen.", "unklar", 1, None, None),
        ('</zitat q="1">', "technik", 1, None, None),
        (f"\nEigen, {MARK}.", "eigen", 1, None, None),
    ]
    marks = result["bericht"]["marken"]
    assert (marks["huelle"], marks["zitat_tag"]) == (1, 1)
    assert (marks["huelle_offen"], marks["zitat_tag_offen"]) == (0, 0)


def test_report_holds_only_counts(tmp_path):
    result = run_ops(tmp_path, [("assistant", AGENT), ("user", OWN)])
    report = result["bericht"]

    def leaves(value):
        if isinstance(value, dict):
            for item in value.values():
                yield from leaves(item)
        else:
            yield value

    assert all(type(leaf) is int for leaf in leaves(report))
    assert report["nachrichten"] == {"user": 1, "assistant": 1}
    assert MARK not in json.dumps(report, ensure_ascii=False)


PASTED = (
    f"Fremder Bericht über den {MARK} am Waldrand, morgens gezählt."
)


def test_quote_of_earlier_pasted_text_keeps_its_class(tmp_path):
    wrapped = f'<pasted_content id="1">{PASTED}</pasted_content id="1">'
    quoted = f"> {PASTED}"
    result = run_ops(
        tmp_path,
        [
            ("user", wrapped),
            ("assistant", "ok"),
            ("user", f"Nochmal:\n\n{quoted}"),
        ],
    )

    assert of(result, 1)[1] == (PASTED, "unklar", 1, None, None)
    assert of(result, 3)[-1] == (
        quoted,
        "unklar",
        2,
        f"{PREFIX}#1",
        None,
    )
    assert result["bericht"]["selbstzitate"]["anzahl"] == 0


def test_quote_over_own_and_pasted_text_is_unclear(tmp_path):
    source = f"{OWN}\n\n<pasted_content>{PASTED}</pasted_content>"
    quoted = f"> {OWN} {PASTED}"
    result = run_ops(
        tmp_path,
        [
            ("user", source),
            ("assistant", "ok"),
            ("user", f"Nochmal:\n\n{quoted}"),
        ],
    )

    assert ("unklar", f"{PREFIX}#1") in classes(result, 3)
    assert all(part[4] is None for part in of(result, 3))


def test_line_separator_in_text_is_no_line_break(tmp_path):
    text = f"Erste Zeile\u2028zweite Zeile, {MARK}."
    record = {
        "kennung": f"{PREFIX}#1",
        "rolle": "user",
        "position": 1,
        "zeit": None,
        "text": text,
    }
    data = tmp_path / "daten"
    data.mkdir()
    (data / "nachrichten.jsonl").write_text(
        json.dumps(record, ensure_ascii=False) + "\n", "utf-8"
    )

    event = ops().split_segments(Context(tmp_path, {}, PARAMS))

    assert event == "segmented"
    (segment,) = read_jsonl(data / "abschnitte.jsonl")
    assert (segment["von"], segment["bis"]) == (0, len(text))
