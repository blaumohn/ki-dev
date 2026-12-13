"""Phase series des Pakets abflachung: take, pruefen, publish und
discard mit Context (ki-dev-ablauf-urq.15.2)."""

from __future__ import annotations

import json

import pytest

from ki_dev.handoff.package_functions import Context
from tests.abflachung_fixtures import PREFIX, delta, new, ops, run_ops

# Markerwort je Menschnachricht; Aussagetexte nennen keines.
FIRST = "Ich möchte einen Apfelbaum im Garten."
AGENT = "Soll der Baum an den Zaun? Oder in die Mitte?"
THIRD = "An den Zaun, neben die Birnbaum-Hecke."
GARDEN = "Ein Baum soll in den Garten."
FENCE = "Der Baum steht am Zaun."
ONE, THREE = "daten/pakete/000001.md", "daten/pakete/000003.md"
TAKE = {
    "pakete": "daten/pakete/*.md",
    "versuche": 2,
    "inline_chars": 9999,
}


def prepare(tmp_path, messages=None):
    run_ops(
        tmp_path,
        messages
        or [("user", FIRST), ("assistant", AGENT), ("user", THIRD)],
    )
    assert ops().build_units(Context(tmp_path, {}, {})) == "unitized"
    return tmp_path


def first_answer(text=GARDEN):
    return delta(1, new("baum", text, [1]))


def third_answer(ziel="A-0001"):
    return delta(
        3,
        new(
            "zaun",
            FENCE,
            [1],
            art="entscheidung",
            kontext=[1],
            bezug=[{"art": "ergaenzt", "ziel": ziel}],
        ),
    )


def take(workdir, **params):
    return ops().take_message(
        Context(workdir, {"skipped": {}}, TAKE | params)
    )


def check(workdir, package, answer):
    return ops().check_package(
        Context(workdir, {"package": package, "answer": answer})
    )


def publish(workdir, package, answer):
    assert check(workdir, package, answer) == "passed"
    event = ops().publish_delta(
        Context(workdir, {"package": package, "answer": answer})
    )
    assert event == "published"


def result(workdir, package):
    return workdir / "results/accepted" / f"{package}.json"


def discard(workdir, *packages):
    findings = [{"package": p, "reason": "falsch"} for p in packages]
    return ops().discard_from(
        Context(workdir, {"sample_rejection": findings})
    )


def test_take_gives_package_file_and_stand_excerpt(tmp_path):
    workdir = prepare(tmp_path)

    selected = take(workdir)

    assert selected["event"] == "selected"
    assert selected["package"] == ONE
    package_file = (workdir / ONE).read_text("utf-8")
    assert selected["package_text"] == package_file
    assert selected["assignment"] == "daten/ausgang/000001.md"
    assert "(noch keine Aussagen)" in selected["assignment_text"]
    assert (workdir / selected["assignment"]).read_text(
        "utf-8"
    ) == selected["assignment_text"]


def test_published_statements_reach_next_assignment(tmp_path):
    workdir = prepare(tmp_path)
    take(workdir)

    publish(workdir, ONE, first_answer())
    selected = take(workdir)

    assert selected["package"] == THREE
    assert "A-0001 [anforderung, mensch, selbstzitat nein]" in (
        selected["assignment_text"]
    )
    assert f"Text: {GARDEN}" in selected["assignment_text"]
    published = json.loads(result(workdir, ONE).read_text("utf-8"))
    assert published["operationen"][0]["aussage"]["stellen"] == [
        {"nachricht": f"{PREFIX}#1", "von": 0, "bis": len(FIRST)}
    ]


def test_published_delta_resolves_context_numbers(tmp_path):
    workdir = prepare(tmp_path)
    publish(workdir, ONE, first_answer())

    publish(workdir, THREE, third_answer())

    published = json.loads(result(workdir, THREE).read_text("utf-8"))
    question = AGENT.index("?") + 1
    assert published["operationen"][0]["aussage"]["kontext"] == [
        {"nachricht": f"{PREFIX}#2", "von": 0, "bis": question}
    ]


def test_retried_package_sees_no_statement_of_younger_message(tmp_path):
    workdir = prepare(tmp_path)
    publish(workdir, ONE, first_answer())
    publish(workdir, THREE, third_answer())
    result(workdir, ONE).unlink()

    selected = take(workdir)

    assert selected["package"] == ONE
    assert FENCE not in selected["assignment_text"]
    assert "A-0" not in selected["assignment_text"]


def test_package_of_position_2_comes_before_position_10(tmp_path):
    messages = [("assistant", AGENT)] * 9 + [("user", THIRD)]
    messages[1] = ("user", FIRST)
    workdir = prepare(tmp_path, messages)

    assert take(workdir)["package"] == "daten/pakete/000002.md"


def test_discard_removes_named_and_all_later_results(tmp_path):
    workdir = prepare(tmp_path)
    publish(workdir, ONE, first_answer())
    publish(workdir, THREE, third_answer())

    assert discard(workdir, THREE) == "discarded"
    assert result(workdir, ONE).is_file()
    assert not result(workdir, THREE).is_file()

    publish(workdir, THREE, third_answer())
    assert discard(workdir, ONE) == "discarded"
    assert discard(workdir, ONE) == "discarded"
    assert not result(workdir, ONE).is_file()
    assert not result(workdir, THREE).is_file()


@pytest.mark.parametrize(
    ("answer", "meldung"),
    [
        (
            third_answer("A-0009"),
            "Operation 0: operationen.0.aussage.bezug.0.ziel: "
            "Ziel unbekannt (A-0009)",
        ),
        (
            delta(3, new("x", FENCE, [9])),
            "Operation 0: operationen.0.aussage.stellen.0: "
            "unbekannte Einheit",
        ),
        (
            delta(1, new("x", FENCE, [1])),
            "nachricht: gehört nicht zur Nachricht des Pakets "
            f"({PREFIX}#1)",
        ),
    ],
    ids=["check_delta", "unbekannte_einheit", "andere_nachricht"],
)
def test_rejected_answer_names_field_path_without_text(
    tmp_path, answer, meldung
):
    workdir = prepare(tmp_path)
    publish(workdir, ONE, first_answer())

    event = check(workdir, THREE, answer)

    assert event == {"event": "rejected", "meldung": meldung}
    assert not result(workdir, THREE).exists()


def test_excerpt_over_limit_stops_take_without_text(tmp_path):
    workdir = prepare(tmp_path)
    long_text = " ".join([GARDEN] * 20)
    publish(workdir, ONE, first_answer(long_text))
    limit = len((workdir / THREE).read_text("utf-8"))

    with pytest.raises(ValueError) as raised:
        take(workdir, inline_chars=limit)

    message = str(raised.value)
    assert message.startswith(f"{THREE}: Stand-Ausschnitt mit ")
    assert f"über der Grenze {limit} " in message
    assert GARDEN not in message
    assert not (workdir / "daten/ausgang/000003.md").exists()
