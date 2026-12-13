"""Zustand state: abgelehnte Deltas zu Urheber, Selbstzitat, Stellen
und Nachricht."""

from __future__ import annotations

import pytest

from tests.abflachung_fixtures import (
    AGENT,
    OWN,
    PREFIX,
    delta,
    new,
    place,
)
from tests.test_abflachung_state import (
    QUOTE_END,
    QUOTED,
    REPLY,
    SELF_END,
    UNCLEAR,
    first,
    rejected,
    write_session,
)

FILE = "results/accepted"


@pytest.fixture
def session(tmp_path):
    return write_session(tmp_path)


def nothing(position, von, bis):
    return {
        "op": "kein_inhalt",
        "stellen": [place(position, von, bis)],
        "grund": "Rückfrage",
    }


def test_human_author_outside_own_segments_is_rejected(session):
    meldung = rejected(
        session,
        a=delta(4, new("p", "Plan", [place(4, 0, len(QUOTED))])),
    )

    assert meldung == (
        f"{FILE}/a.json: Operation 0: operationen.0: Urheber mensch "
        "außerhalb eigener Abschnitte (A-0001)"
    )


def test_change_to_human_with_older_foreign_place_is_rejected(session):
    agent_part = delta(
        4,
        new("p", "Plan", [place(4, 0, QUOTE_END)], urheber="agent"),
        nothing(4, QUOTE_END, len(QUOTED)),
    )
    change = delta(
        5,
        {
            "op": "aendern",
            "ziel": "A-0001",
            "felder": {"urheber": "mensch"},
            "stellen": [place(5, UNCLEAR.index("Nein"), len(UNCLEAR))],
            "kontext": [],
        },
    )

    meldung = rejected(session, a=agent_part, b=change)

    assert meldung == (
        f"{FILE}/b.json: Operation 0: operationen.0: Urheber mensch "
        "außerhalb eigener Abschnitte (A-0001)"
    )


def test_mixed_self_quote_is_rejected_also_after_change(session):
    mixed = delta(3, new("m", "Gemischt", [place(3, 0, len(REPLY))]))
    assert rejected(session, a=mixed) == (
        f"{FILE}/a.json: Operation 0: operationen.0: Stellen teils in, "
        "teils außerhalb von Selbstzitaten (A-0001)"
    )
    (session / FILE / "a.json").unlink()
    change = delta(
        3,
        {
            "op": "aendern",
            "ziel": "A-0001",
            "felder": {"art": "bedingung"},
            "stellen": [place(3, 0, SELF_END)],
            "kontext": [],
        },
        nothing(3, SELF_END, len(REPLY)),
    )

    assert rejected(session, a=first(), b=change) == (
        f"{FILE}/b.json: Operation 0: operationen.0: Stellen teils in, "
        "teils außerhalb von Selbstzitaten (A-0001)"
    )


def test_place_outside_delta_message_or_its_length_is_rejected(session):
    whole = [place(1, 0, len(OWN))]
    foreign = delta(1, new("w", "G", whole + [place(3, 0, 5)]))
    assert rejected(session, a=foreign) == (
        f"{FILE}/a.json: Operation 0: operationen.0.aussage.stellen.1: "
        f"nicht in der Nachricht des Deltas ({PREFIX}#3:0-5)"
    )
    end = len(OWN) + 1
    too_long = delta(1, new("w", "G", [place(1, 0, end)]))
    assert rejected(session, a=too_long) == (
        f"{FILE}/a.json: Operation 0: operationen.0.aussage.stellen.0: "
        f"außerhalb der Länge der Nachricht ({PREFIX}#1:0-{end})"
    )


def test_context_in_younger_message_is_rejected(session):
    younger = place(5, 0, 4)
    meldung = rejected(
        session,
        a=delta(
            4,
            new(
                "a",
                "Anders",
                [place(4, QUOTE_END, len(QUOTED))],
                kontext=[younger],
            ),
        ),
    )

    assert meldung == (
        f"{FILE}/a.json: Operation 0: operationen.0.aussage.kontext.0: "
        f"nicht älter als die Nachricht des Deltas ({PREFIX}#5:0-4)"
    )


def test_second_delta_or_missing_message_is_rejected(session):
    assert rejected(session, a=first(), b=first()) == (
        f"{FILE}/b.json: nachricht: zweites Delta zur Nachricht "
        f"({PREFIX}#1)"
    )
    (session / FILE / "b.json").unlink()
    missing = delta(9, new("w", "G", [place(9, 0, 1)]))
    assert rejected(session, b=missing) == (
        f"{FILE}/b.json: nachricht: keine Menschnachricht im Bestand "
        f"({PREFIX}#9)"
    )
    agent = delta(2, new("w", "G", [place(2, 0, len(AGENT))]))
    (session / FILE / "b.json").unlink()
    assert rejected(session, b=agent).endswith(
        f"keine Menschnachricht im Bestand ({PREFIX}#2)"
    )
