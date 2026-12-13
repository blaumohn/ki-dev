"""resolve_answer: Stellen aus aendern, bereits_enthalten und
kein_inhalt gegen echte Abschnitte aus split_segments."""

from __future__ import annotations

from tests.abflachung_fixtures import AGENT, OWN, delta, new, place
from tests.test_abflachung_units import (
    answer,
    kennung,
    message,
    module,
    resolve,
    session,  # noqa: F401
)


def wording(result, places):
    texts = {m["kennung"]: m["text"] for m in result["nachrichten"]}
    return [texts[p["nachricht"]][p["von"] : p["bis"]] for p in places]


def test_resolve_sets_places_of_change_evidence_and_no_content(
    session,  # noqa: F811
):
    numbers = answer(
        3,
        {
            "op": "aendern",
            "ziel": "A-0001",
            "felder": {"text": "Garten und Teich"},
            "stellen": [3],
            "kontext": [1],
        },
        {"op": "bereits_enthalten", "ziel": "A-0001", "nachweis": [1]},
        {"op": "kein_inhalt", "stellen": [2], "grund": "Rest"},
    )

    delta_3, findings = resolve(session, 3, numbers)

    assert findings == []
    change, known, nothing = delta_3["operationen"]
    assert wording(session, change["stellen"]) == [
        "Dazu noch: der Teich bleibt offen für alle Frösche."
    ]
    assert [p["nachricht"] for p in change["kontext"]] == [kennung(2)]
    assert wording(session, change["kontext"]) == [
        AGENT[: AGENT.index(" Die Durchlaufzeit")]
    ]
    assert wording(session, known["nachweis"]) == [OWN[:-1]]
    assert wording(session, nothing["stellen"]) == ["."]
    assert check_after_first(session, delta_3) == []


def check_after_first(result, later):
    """``later`` gegen den Stand nach dem Delta der Nachricht 1."""
    state = module("state")
    positions = {
        m["kennung"]: m["position"] for m in result["nachrichten"]
    }
    first = delta(1, new("w", "Garten", [place(1, 0, len(OWN))]))
    stand = state.apply_delta(state.EMPTY, first, positions)
    assert message(result, 1)["text"] == OWN
    return module("delta_check").check_delta(
        stand, result["abschnitte"], result["nachrichten"], later
    )
