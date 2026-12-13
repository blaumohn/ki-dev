"""Zustand state: Deltas gegen echte Abschnitte aus split_segments."""

from __future__ import annotations

import json

import pytest

from tests.abflachung_fixtures import (
    AGENT,
    MARK,
    OWN,
    PREFIX,
    build_state,
    delta,
    new,
    place,
    run_ops,
    stand_files,
    write_deltas,
)

REPLY = f"{OWN}\n\nDazu noch: der Teich bleibt offen für alle Frösche."
QUOTED = f"> {AGENT}\n\nDas sehe ich anders."
UNCLEAR = "> Ein fremder Satz ohne Herkunft hier.\n\nNein."
# Abschnittsgrenzen dieser Nachrichten nach split_segments.
SELF_END = len(OWN) - 1
QUOTE_END = QUOTED.index("\nDas")
UNCLEAR_END = UNCLEAR.index("\nNein")


@pytest.fixture
def session(tmp_path):
    return write_session(tmp_path)


def write_session(tmp_path):
    """Bestand und Abschnitte der fünf Testnachrichten."""
    result = run_ops(
        tmp_path,
        [
            ("user", OWN),
            ("assistant", AGENT),
            ("user", REPLY),
            ("user", QUOTED),
            ("user", UNCLEAR),
        ],
    )
    assert [s["klasse"] for s in result["abschnitte"]] == [
        "eigen",
        "eigen",
        "eigen",
        "fremdprosa",
        "eigen",
        "unklar",
        "eigen",
    ]
    return tmp_path


def first():
    return delta(
        1, new("wunsch", f"Alt {MARK}", [place(1, 0, len(OWN))])
    )


def reply_as_known():
    return delta(
        3,
        {
            "op": "bereits_enthalten",
            "ziel": "A-0001",
            "nachweis": [place(3, 0, len(REPLY))],
        },
    )


def stand(directory):
    return json.loads((directory / "daten" / "stand.json").read_bytes())


def sections(directory):
    """stand.md je Abschnittsüberschrift."""
    text = (directory / "daten" / "stand.md").read_text("utf-8")
    return dict(part.split("\n", 1) for part in text.split("\n## ")[1:])


def test_same_deltas_give_same_bytes_in_any_file_order(session):
    write_deltas(session, a=first(), b=reply_as_known())
    assert build_state(session) == "applied"
    before = stand_files(session)
    for path in (session / "results" / "accepted").iterdir():
        path.unlink()
    write_deltas(session, b=first(), a=reply_as_known())

    assert build_state(session) == "applied"
    assert stand_files(session) == before


def test_change_replaces_text_and_keeps_delta_files(session):
    change = delta(
        3,
        {
            "op": "aendern",
            "ziel": "A-0001",
            "felder": {"text": "Neu gefasst", "art": "entscheidung"},
            "stellen": [place(3, SELF_END, len(REPLY))],
            "kontext": [],
        },
        {
            "op": "bereits_enthalten",
            "ziel": "A-0001",
            "nachweis": [place(3, 0, SELF_END)],
        },
    )
    write_deltas(session, a=first(), b=change)
    files = sorted((session / "results").rglob("*.json"))
    before = [path.read_bytes() for path in files]

    assert build_state(session) == "applied"

    for content in stand_files(session):
        assert f"Alt {MARK}".encode() not in content
        assert b"Neu gefasst" in content
    assert [path.read_bytes() for path in files] == before
    (item,) = stand(session)["aussagen"]
    assert item["art"] == "entscheidung"
    assert item["stellen"] == [
        place(1, 0, len(OWN)),
        place(3, SELF_END, len(REPLY)),
    ]


def test_new_statements_get_running_ids_and_local_keys_resolve(
    session,
):
    whole = [place(1, 0, len(OWN))]
    write_deltas(
        session,
        a=delta(
            1,
            new("wunsch", "Garten", whole),
            new(
                "grund",
                "Sonne",
                whole,
                art="begruendung",
                bezug=[{"art": "bedingt", "ziel": "wunsch"}],
            ),
            {
                "op": "bezug",
                "quelle": "wunsch",
                "art": "ergaenzt",
                "ziel": "grund",
            },
        ),
    )

    assert build_state(session) == "applied"

    items = stand(session)["aussagen"]
    assert [item["id"] for item in items] == ["A-0001", "A-0002"]
    assert items[0]["bezug"] == [{"art": "ergaenzt", "ziel": "A-0002"}]
    assert items[1]["bezug"] == [{"art": "bedingt", "ziel": "A-0001"}]


def test_already_contained_leaves_stand_unchanged_and_covers(session):
    write_deltas(session, a=first())
    assert build_state(session) == "applied"
    alone = stand(session)
    write_deltas(session, b=reply_as_known())

    assert build_state(session) == "applied"
    assert stand(session) == alone


def test_agent_unknown_and_self_quote_stay_out_of_human_stance(
    session,
):
    write_deltas(
        session,
        a=delta(
            3,
            new(
                "zitat",
                "Selbst",
                [place(3, 0, SELF_END)],
                selbstzitat=True,
            ),
            new(
                "teich",
                "Teich",
                [place(3, SELF_END, len(REPLY))],
                urheber="unbekannt",
            ),
        ),
        b=delta(
            4,
            new(
                "plan",
                "Plan",
                [place(4, 0, QUOTE_END)],
                urheber="agent",
            ),
            new("anders", "Anders", [place(4, QUOTE_END, len(QUOTED))]),
        ),
    )

    assert build_state(session) == "applied"

    parts = sections(session)
    assert "Anders" in parts["Haltung des Menschen"]
    for other in ("Selbst", "Teich", "Plan"):
        assert other not in parts["Haltung des Menschen"]
    assert "Selbst" in parts["Selbstzitate (nur Verweis)"]
    assert "Plan" in parts["Vom Agenten"]
    assert "Teich" in parts["Urheber unbekannt"]


def test_context_in_older_agent_message_is_listed(session):
    agent = place(2, 0, len(AGENT))
    write_deltas(
        session,
        a=delta(
            4,
            new(
                "anders",
                "Anders",
                [place(4, QUOTE_END, len(QUOTED))],
                kontext=[agent],
            ),
        ),
    )

    assert build_state(session) == "applied"

    assert stand(session)["aussagen"][0]["kontext"] == [agent]
    assert f"Kontext: {PREFIX}#2:0-{len(AGENT)}" in (
        session / "daten" / "stand.md"
    ).read_text("utf-8")


def test_stand_md_lists_unprocessed_messages_and_unclear_segments(
    session,
):
    write_deltas(session, a=first())

    assert build_state(session) == "applied"

    listed = sections(session)["Nicht verarbeitet"]
    assert (
        f"Menschnachrichten ohne Delta: {PREFIX}#3, {PREFIX}#4, "
        f"{PREFIX}#5"
    ) in listed
    assert f"Unklare Abschnitte ohne Stelle: {PREFIX}#5:0-" in listed
    write_deltas(
        session,
        b=delta(
            5,
            {
                "op": "kein_inhalt",
                "stellen": [place(5, 0, len(UNCLEAR))],
                "grund": "Rückfrage",
            },
        ),
    )
    assert build_state(session) == "applied"
    assert (
        "Unklare Abschnitte ohne Stelle: -"
        in sections(session)["Nicht verarbeitet"]
    )


def rejected(directory, **deltas):
    write_deltas(directory, **deltas)
    event = build_state(directory)
    assert event["event"] == "invalid"
    assert MARK not in event["meldung"]
    assert not (directory / "daten" / "stand.json").exists()
    assert not (directory / "daten" / "stand.md").exists()
    return event["meldung"]


def test_rejected_delta_names_file_operation_and_field_path(session):
    broken = delta(
        1,
        new("wunsch", f"Text {MARK}", [place(1, 0, len(OWN))]),
        {"op": "bereits_enthalten"},
    )

    assert rejected(session, a=broken) == (
        "results/accepted/a.json: Operation 1: operationen.1.nachweis "
        "fehlt; Operation 1: operationen.1.ziel fehlt"
    )


def test_uncovered_own_character_is_rejected(session):
    meldung = rejected(
        session, a=delta(1, new("w", "Garten", [place(1, 0, 10)]))
    )

    assert meldung == (
        "results/accepted/a.json: operationen: eigener Abschnitt nicht "
        f"abgedeckt ({PREFIX}#1:0-{len(OWN)})"
    )


@pytest.mark.parametrize(
    ("operation", "expected"),
    [
        (
            {
                "op": "bezug",
                "quelle": "w",
                "art": "ergaenzt",
                "ziel": "x",
            },
            "Operation 1: operationen.1.ziel: Ziel unbekannt (x)",
        ),
        (
            {"op": "bezug", "quelle": "w", "art": "folgt", "ziel": "w"},
            "Operation 1: operationen.1.art: verletzt enum",
        ),
        (
            {
                "op": "bereits_enthalten",
                "ziel": "A-0009",
                "nachweis": [],
            },
            "Operation 1: operationen.1.nachweis: verletzt minItems",
        ),
        (
            new("x", "G", [place(1, 0, 1)], art="wunsch"),
            "Operation 1: operationen.1.aussage.art: verletzt enum",
        ),
    ],
)
def test_unknown_target_and_foreign_kind_are_rejected(
    session, operation, expected
):
    whole = [place(1, 0, len(OWN))]
    meldung = rejected(
        session, a=delta(1, new("w", "G", whole), operation)
    )

    assert meldung == f"results/accepted/a.json: {expected}"
