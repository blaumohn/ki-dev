"""Zustand units: Einheiten, Paketdateien, Antwortform und
``resolve_answer`` gegen echte Abschnitte aus split_segments."""

from __future__ import annotations

import json
from importlib import import_module

import pytest

from ki_dev.handoff.package_functions import Context
from tests.abflachung_fixtures import (
    AGENT,
    MARK,
    NAME,
    OWN,
    PARAMS,
    PREFIX,
    new,
    ops,
    read_jsonl,
    run_ops,
    write_snapshot,
)
from tests.test_abflachung_state import QUOTED, REPLY, UNCLEAR

LISTED = (
    "Bitte so:\n- Erstens das Beet.\n1. Dann der Teich. Danach Pause!\n"
    "  Fertig?"
)
COLON = f"{OWN[:-1]}:\nNoch etwas."
QUESTION = f"{OWN[:-1]}?\nSonst nichts."
SESSION = [
    ("user", OWN),
    ("assistant", AGENT),
    ("user", REPLY),
    ("user", QUOTED),
    ("user", UNCLEAR),
    ("user", LISTED),
]


def module(name):
    return import_module(f"{ops().__name__}.{name}")


def unitize(tmp_path, messages):
    """Bestand, Abschnitte und Einheiten wie im Ablauf."""
    result = run_ops(tmp_path, messages)
    assert ops().build_units(Context(tmp_path, {}, {})) == "unitized"
    return result | {
        "einheiten": read_jsonl(tmp_path / "daten" / "einheiten.jsonl")
    }


def kennung(position):
    return f"{PREFIX}#{position}"


def message(result, position):
    (found,) = [
        m
        for m in result["nachrichten"]
        if m["kennung"] == kennung(position)
    ]
    return found


def wording(result, position):
    text = message(result, position)["text"]
    return [
        (text[u["von"] : u["bis"]], u["klasse"])
        for u in result["einheiten"]
        if u["nachricht"] == kennung(position)
    ]


@pytest.fixture
def session(tmp_path):
    return unitize(tmp_path, SESSION)


def test_units_split_sentences_list_items_and_lines(session):
    assert wording(session, 6) == [
        ("Bitte so:", "eigen"),
        ("- Erstens das Beet.", "eigen"),
        ("1. Dann der Teich.", "eigen"),
        ("Danach Pause!", "eigen"),
        ("Fertig?", "eigen"),
    ]
    assert [klasse for _, klasse in wording(session, 2)] == [
        "agent",
        "agent",
    ]


def test_units_end_at_segment_boundaries_with_their_class(session):
    assert wording(session, 3)[-2:] == [
        (".", "eigen"),
        (
            "Dazu noch: der Teich bleibt offen für alle Frösche.",
            "eigen",
        ),
    ]
    assert wording(session, 4)[-1] == ("Das sehe ich anders.", "eigen")
    assert {klasse for _, klasse in wording(session, 4)[:-1]} == {
        "fremdprosa"
    }


def test_no_unit_crosses_a_segment_boundary(session):
    for unit in session["einheiten"]:
        segments = [
            s
            for s in session["abschnitte"]
            if s["nachricht"] == unit["nachricht"]
        ]
        if not segments:
            assert unit["klasse"] == "agent"
            continue
        (inside,) = [
            s
            for s in segments
            if s["von"] <= unit["von"] and unit["bis"] <= s["bis"]
        ]
        assert inside["klasse"] == unit["klasse"]


def test_every_non_space_character_lies_in_exactly_one_unit(session):
    for record in session["nachrichten"]:
        text = record["text"]
        hits = [0] * len(text)
        own = [
            u
            for u in session["einheiten"]
            if u["nachricht"] == record["kennung"]
        ]
        assert [u["nr"] for u in own] == list(range(1, len(own) + 1))
        for unit in own:
            part = text[unit["von"] : unit["bis"]]
            assert part and part == part.strip()
            for index in range(unit["von"], unit["bis"]):
                hits[index] += 1
        assert all(
            hits[i] == 1
            for i, char in enumerate(text)
            if not char.isspace()
        )
        assert max(hits, default=0) <= 1


def test_package_lists_own_units_with_classes_and_previous_agent(
    session, tmp_path
):
    text = (tmp_path / "daten" / "pakete" / "000004.md").read_text(
        "utf-8"
    )

    assert text.startswith(f"# Nachricht {kennung(4)}\n")
    assert f"## Vorige Agentennachricht {kennung(2)}\n" in text
    assert (
        "\nK2 [agent] Die Durchlaufzeit sinkt deutlich, sagt der "
        f"{MARK}.\n" in text
    )
    assert "\nE3 [eigen] Das sehe ich anders.\n" in text
    assert text.index("K1 [agent]") < text.index("E1 [fremdprosa]")


def test_first_message_package_has_no_previous_agent(session, tmp_path):
    packages = tmp_path / "daten" / "pakete"
    text = (packages / "000001.md").read_text("utf-8")

    assert "Agentennachricht" not in text
    assert "\nE1 [eigen] Ich möchte" in text
    assert sorted(path.name for path in packages.iterdir()) == [
        f"00000{position}.md" for position in (1, 3, 4, 5, 6)
    ]


def test_package_marks_units_from_self_quotes(session, tmp_path):
    text = (tmp_path / "daten" / "pakete" / "000003.md").read_text(
        "utf-8"
    )

    assert "\nE1 [eigen, Selbstzitat] Ich möchte" in text
    assert "\nE2 [eigen] .\n" in text
    notes = [
        unit.get("vermerk")
        for unit in session["einheiten"]
        if unit["nachricht"] == kennung(3)
    ]
    assert notes == ["selbstzitat", None, None]


def test_second_run_with_smaller_inventory_leaves_no_old_package(
    session, tmp_path
):
    packages = tmp_path / "daten" / "pakete"
    (packages / "notiz.txt").write_text(MARK, "utf-8")

    unitize(tmp_path, [("user", OWN)])

    assert sorted(path.name for path in packages.iterdir()) == [
        "000001.md",
        "notiz.txt",
    ]


def test_package_of_position_two_precedes_position_ten(tmp_path):
    roles = ["assistant"] * 10
    roles[1] = roles[9] = "user"
    unitize(tmp_path, [(role, OWN) for role in roles])

    assert sorted(
        path.relative_to(tmp_path).as_posix()
        for path in (tmp_path / "daten" / "pakete").glob("*.md")
    ) == ["daten/pakete/000002.md", "daten/pakete/000010.md"]


def test_session_without_human_message_writes_no_package(tmp_path):
    write_snapshot(tmp_path, [("assistant", AGENT)])
    for step, params in (
        (ops().build_inventory, {"snapshot": NAME}),
        (ops().split_segments, PARAMS),
    ):
        assert isinstance(step(Context(tmp_path, {}, params)), str)

    assert ops().build_units(Context(tmp_path, {}, {})) == "unitized"

    assert len(read_jsonl(tmp_path / "daten" / "einheiten.jsonl")) == 2
    assert not (tmp_path / "daten" / "pakete").exists()


def test_position_from_a_million_is_invalid_with_field_path(tmp_path):
    data = tmp_path / "daten"
    data.mkdir()
    record = {
        "kennung": kennung(10**6),
        "rolle": "user",
        "position": 10**6,
        "zeit": None,
        "text": MARK,
    }
    (data / "nachrichten.jsonl").write_text(json.dumps(record) + "\n")
    (data / "abschnitte.jsonl").write_text("")

    event = ops().build_units(Context(tmp_path, {}, {}))

    assert event == {
        "event": "invalid",
        "meldung": (
            "nachrichten.jsonl: Zeile 1: position: verletzt maximum"
        ),
    }
    assert not (data / "einheiten.jsonl").exists()
    assert not (data / "pakete").exists()


def resolve(result, position, answer):
    nachricht = message(result, position)
    vorige = module("units").previous_agent(
        result["nachrichten"], nachricht
    )
    return module("answer_contract").resolve_answer(
        answer, result["einheiten"], nachricht, vorige
    )


def answer(position, *operationen):
    return {
        "nachricht": kennung(position),
        "operationen": list(operationen),
    }


def check(result, delta):
    return module("delta_check").check_delta(
        module("state").EMPTY,
        result["abschnitte"],
        result["nachrichten"],
        delta,
    )


def test_resolve_sets_unit_places_and_context(session):
    numbers = answer(4, new("p", "Anders", [3], kontext=[2]))
    numbers["operationen"].append(
        {"op": "kein_inhalt", "stellen": [1, 2], "grund": "Zitat"}
    )

    delta, findings = resolve(session, 4, numbers)

    assert findings == []
    statement = delta["operationen"][0]["aussage"]
    text = message(session, 4)["text"]
    ((place,),) = [statement["stellen"]]
    assert place["nachricht"] == kennung(4)
    assert text[place["von"] : place["bis"]] == "Das sehe ich anders."
    ((context,),) = [statement["kontext"]]
    assert context["nachricht"] == kennung(2)
    assert AGENT[context["von"] : context["bis"]] == (
        f"Die Durchlaufzeit sinkt deutlich, sagt der {MARK}."
    )
    assert len(delta["operationen"]) == 2
    assert check(session, delta) == []


def test_unknown_unit_number_is_finding_without_text(session):
    delta, findings = resolve(
        session, 4, answer(4, new("p", MARK, [3, 9]))
    )

    assert delta is None
    assert [f.describe() for f in findings] == [
        "Operation 0: operationen.0.aussage.stellen.1: "
        "unbekannte Einheit"
    ]
    assert findings[0].kennung is None


def test_context_without_previous_agent_message_is_finding(session):
    delta, findings = resolve(
        session, 1, answer(1, new("w", "Garten", [1], kontext=[1]))
    )

    assert delta is None
    assert [(f.operation, f.path, f.rule) for f in findings] == [
        (
            0,
            "operationen.0.aussage.kontext.0",
            ": keine vorige Agentennachricht",
        )
    ]


def test_answer_with_von_and_bis_is_schema_finding(session):
    places = [{"nachricht": kennung(1), "von": 0, "bis": len(OWN)}]

    delta, findings = resolve(
        session, 1, answer(1, new("w", "G", places))
    )

    assert delta is None
    assert [(f.operation, f.path, f.rule) for f in findings] == [
        (0, "operationen.0.aussage.stellen.0", ": verletzt type")
    ]


def test_unnamed_colon_is_covered_and_question_mark_is_not(tmp_path):
    result = unitize(
        tmp_path,
        [
            ("user", OWN),
            ("assistant", AGENT),
            ("user", COLON),
            ("user", QUESTION),
        ],
    )
    assert wording(result, 3)[1] == (":", "eigen")
    assert wording(result, 4)[1] == ("?", "eigen")

    colon, colon_findings = resolve(
        result, 3, answer(3, new("n", "Noch", [3]), _self_quote(1))
    )
    question, question_findings = resolve(
        result, 4, answer(4, new("n", "Noch", [3]), _self_quote(1))
    )

    assert colon_findings == question_findings == []
    assert colon["operationen"][-1] == {
        "op": "kein_inhalt",
        "stellen": [
            {
                "nachricht": kennung(3),
                "von": len(OWN) - 1,
                "bis": len(OWN),
            }
        ],
        "grund": "Satzzeichen",
    }
    assert check(result, colon) == []
    assert len(question["operationen"]) == 2
    assert [f.rule for f in check(result, question)] == [
        ": eigener Abschnitt nicht abgedeckt"
    ]


def _self_quote(number):
    return {
        "op": "kein_inhalt",
        "stellen": [number],
        "grund": "Selbstzitat",
    }
