"""Ablauf trennung (ki-dev-ablauf-urq.13): Markiervorlage, Gold,
Messung M1 und Lauf mit echtem ki-dev an erfundenen Sitzungen."""

from __future__ import annotations

import importlib
import json

import pytest

from ki_dev.cli import main
from ki_dev.flow.model import load_flow_file
from ki_dev.flow.package import import_ops
from ki_dev.handoff.package_functions import Context
from tests.abflachung_fixtures import AGENT, MARK, OWN, PACKAGE, run_ops
from tests.abflachung_run_fixtures import real as real  # noqa: F401

FLOW = load_flow_file(PACKAGE / "trennung.toml")
DEFAULTS = {name: op.params for name, op in FLOW.bindings.items()}
FOREIGN = (
    f"Bitte prüfe dabei jeden {MARK} am Zaun ganz genau und notiere "
    "alles in der Liste"
)
SECOND = f"Kurz noch: der {MARK} bleibt draußen."


def ops():
    return import_ops(FLOW)


@pytest.fixture
def session(tmp_path):
    """Arbeitsordner von abflachung mit Bestand und Abschnitten und
    ein getrenntes workdir für trennung."""
    source = tmp_path / "abflachung"
    source.mkdir()
    run_ops(
        source,
        [
            ("assistant", AGENT),
            ("user", f"{OWN}\n\n{FOREIGN}"),
            ("user", SECOND),
        ],
    )
    work = tmp_path / "trennung"
    work.mkdir()
    return source, work


def template(work, source, **params):
    values = DEFAULTS["template"] | {"abflachung": str(source)} | params
    return ops().write_template(Context(work, {}, values))


def measure_event(work, source, **params):
    marking = template(work, source)["markierung"]
    values = DEFAULTS["measure"] | params
    return ops().measure_split(
        Context(work, {"markierung": marking}, values)
    )


def checked(work, *, replace=()):
    path = work / "markierung.txt"
    text = path.read_text("utf-8").replace(
        "geprüft: nein", "geprüft: ja"
    )
    for old, new in replace:
        text = text.replace(old, new)
    path.write_text(text, "utf-8")


def report(work):
    return json.loads((work / "m1.json").read_text("utf-8"))


def messages(source):
    lines = (source / "daten" / "nachrichten.jsonl").read_text("utf-8")
    return [json.loads(line) for line in lines.splitlines()]


def test_template_lists_user_messages_in_position_order(session):
    source, work = session

    assert template(work, source)["event"] == "written"

    users = [m for m in messages(source) if m["rolle"] == "user"]
    expected = "".join(
        f"§§ nachricht {m['kennung']}\ngeprüft: nein\n{m['text']}\n"
        for m in users
    )
    assert (work / "markierung.txt").read_text("utf-8") == expected
    assert AGENT not in expected


def test_checked_template_without_marks_reads_back_the_texts(session):
    source, work = session
    marking = template(work, source)["markierung"]
    checked(work)
    gold_template = importlib.import_module(
        f"{ops().__package__}.gold_template"
    )

    gold = gold_template.read_gold(
        (work / "markierung.txt").read_text("utf-8"),
        "markierung.txt",
        messages(source),
        marking,
    )

    users = [m for m in messages(source) if m["rolle"] == "user"]
    assert gold == [
        {"kennung": m["kennung"], "fremd": [], "selbstzitat": []}
        for m in users
    ]


def test_report_names_thresholds_and_numbers_without_text(session):
    source, work = session
    template(work, source)
    checked(work, replace=((FOREIGN, f"§{{{FOREIGN}}}§"),))

    assert measure_event(work, source) == "reported"

    result = report(work)
    assert result["schwellen"] == {
        "satz_woerter": 6,
        "fremd_als_eigen_max": 0,
        "ausbeute_min": 0.8,
    }
    total = result["gesamt"]
    assert set(total) >= {
        "fremd_als_eigen",
        "ausbeute",
        "selbstzitate",
        "anteil_unklar",
        "grenzabstand",
    }
    assert total["ausbeute"]["anteil"] == 1.0
    assert MARK not in (work / "m1.json").read_text("utf-8")


def test_foreign_sentence_counted_as_own_fails(session):
    """Die Abschnitte nennen alles eigen; eine fremde Stelle ab
    Satzlänge verletzt die Reinheit."""
    source, work = session
    template(work, source)
    checked(work, replace=((FOREIGN, f"§{{{FOREIGN}}}§"),))

    measure_event(work, source)

    result = report(work)
    assert result["gesamt"]["fremd_als_eigen"]["anzahl"] == 1
    assert result["ergebnis"] == "nicht_bestanden"
    distance = result["gesamt"]["grenzabstand"]["fremd"]
    # Die fremde Stelle schließt die Nachricht ab: eine Grenze.
    assert (distance["grenzen"], distance["ohne_gegenstueck"]) == (1, 1)
    assert distance["median"] is None


def test_short_foreign_place_and_full_yield_pass(session):
    source, work = session
    template(work, source)
    checked(work, replace=(("draußen", "§{draußen}§"),))

    measure_event(work, source)

    result = report(work)
    assert result["gesamt"]["fremd_als_eigen"]["anzahl"] == 0
    assert result["gesamt"]["fremd_als_eigen"]["zeichen"] == len(
        "draußen"
    )
    assert result["ergebnis"] == "bestanden"


def test_yield_below_threshold_fails(session):
    """Die zweite Nachricht gilt dem Werkzeug als unklar."""
    source, work = session
    template(work, source)
    checked(work)
    path = source / "daten" / "abschnitte.jsonl"
    lines = [
        json.loads(line)
        for line in path.read_text("utf-8").splitlines()
    ]
    path.write_text(
        "".join(
            json.dumps(
                line | {"klasse": "unklar"}
                if line["nachricht"].endswith("#3")
                else line
            )
            + "\n"
            for line in lines
        ),
        "utf-8",
    )

    measure_event(work, source, ausbeute_min=0.95)

    result = report(work)
    yield_ = result["gesamt"]["ausbeute"]
    assert 0 < yield_["erkannt"] < yield_["zeichen"]
    assert result["gesamt"]["anteil_unklar"] > 0
    assert result["ergebnis"] == "nicht_bestanden"


def test_self_quotes_are_reported_separately(session):
    source, work = session
    template(work, source)
    checked(work, replace=((SECOND, f"§[{SECOND}]§"),))

    measure_event(work, source)

    quotes = report(work)["gesamt"]["selbstzitate"]
    assert quotes["anzahl"] == 1
    assert quotes["ausbeute"] == 1.0


def test_only_foreign_text_gives_zero_denominator(session):
    source, work = session
    template(work, source)
    users = [m for m in messages(source) if m["rolle"] == "user"]
    checked(
        work,
        replace=[(m["text"], f"§{{{m['text']}}}§") for m in users],
    )

    measure_event(work, source)

    assert report(work)["ergebnis"] == "nenner_null"


def test_whitespace_changes_give_the_same_report(session):
    source, work = session
    template(work, source)
    checked(work, replace=((FOREIGN, f"§{{{FOREIGN}}}§"),))
    measure_event(work, source)
    first = (work / "m1.json").read_bytes()
    path = work / "markierung.txt"
    path.write_text(
        path.read_text("utf-8")
        .replace("\n", "  \r\n")
        .replace(" ", "  "),
        "utf-8",
    )

    measure_event(work, source)

    assert (work / "m1.json").read_bytes() == first


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (("geprüft: ja", "geprüft: nein"), "Zeile 2: "),
        ((FOREIGN, f"§{{{FOREIGN}"), "markierung.txt: Zeile 5: "),
        (
            (FOREIGN, f"§{{§[{FOREIGN}]§}}§"),
            "markierung.txt: Zeile 5: ",
        ),
        ((FOREIGN, f"§{{{FOREIGN}]§"), "markierung.txt: Zeile 5: "),
        (("Garten", "Hof"), "markierung.txt: Zeile 3: "),
        (
            (
                "nachricht 261213T10_aaaa1111#3",
                "nachricht 261213T10_aaaa1111#9",
            ),
            "markierung.txt: Zeile 6: Kennung außerhalb des Bestands",
        ),
    ],
)
def test_invalid_marking_names_file_and_line_without_text(
    session, change, expected
):
    source, work = session
    template(work, source)
    checked(work, replace=(change,))

    event = measure_event(work, source)

    assert event["event"] == "invalid"
    assert expected in event["meldung"]
    assert MARK not in event["meldung"]
    assert not (work / "m1.json").exists()


def test_segments_outside_gold_name_file_and_line(session, tmp_path):
    source, work = session
    template(work, source)
    checked(work)
    path = source / "daten" / "abschnitte.jsonl"
    lines = path.read_text("utf-8").splitlines()
    extra = json.loads(lines[0]) | {"nachricht": "261213T10_aaaa1111#9"}
    path.write_text(
        "\n".join([*lines, json.dumps(extra)]) + "\n", "utf-8"
    )

    event = measure_event(work, source)

    assert event["meldung"] == (
        f"abschnitte.jsonl: Zeile {len(lines) + 1}: "
        "Nachricht außerhalb des Golds"
    )


@pytest.mark.parametrize("text", [f"§{{ {MARK}", f"x\n§§ {MARK}"])
def test_marker_in_message_writes_no_template(tmp_path, text):
    source = tmp_path / "abflachung"
    source.mkdir()
    run_ops(source, [("user", f"{OWN} {text}")])
    work = tmp_path / "trennung"
    work.mkdir()

    event = template(work, source)

    assert event["event"] == "invalid"
    assert MARK not in event["meldung"]
    assert not (work / "markierung.txt").exists()


def test_present_template_stays_byte_identical(session):
    source, work = session
    path = work / "markierung.txt"
    path.write_bytes(b"\xffbeliebig")

    event = template(work, source)

    assert event["event"] == "present"
    assert path.read_bytes() == b"\xffbeliebig"


@pytest.mark.parametrize("inner", ["", "unter"])
def test_workdir_in_abflachung_is_rejected(session, inner):
    source, _ = session
    work = source / inner
    work.mkdir(exist_ok=True)

    event = template(work, source)

    assert event == {
        "event": "invalid",
        "meldung": "workdir: liegt im Arbeitsordner von abflachung",
        "markierung": None,
    }
    assert not (work / "markierung.txt").exists()


def start(capsys, tmp_path, work, source, run_id):
    profile = tmp_path / "profil.toml"
    profile.write_text(
        f"workdir = {json.dumps(str(work))}\n"
        'access_profile = "write"\n'
        f"[params.template]\nabflachung = {json.dumps(str(source))}\n"
        "[finalization]\n"
        f"target_workdir = {json.dumps(str(work))}\n"
        'target_ref = "HEAD"\ncommit_message = "Ergebnis"\n',
        encoding="utf-8",
    )
    args = ["-f", "trennung", "start", "x-1", "--profile", str(profile)]
    args += ["--run-id", run_id, "--runs-dir", str(tmp_path / "runs")]
    with pytest.raises(SystemExit):
        main(args)
    out, err = capsys.readouterr()
    assert out, err
    return json.loads(out)["state"], err


def test_real_runs_stop_at_marking_then_write_report(
    capsys, tmp_path, real
):
    source = tmp_path / "abflachung"
    source.mkdir()
    run_ops(source, [("assistant", AGENT), ("user", OWN)])

    state, err = start(capsys, tmp_path, real, source, "erster")
    assert state == "marking_open", err
    assert not (real / "m1.json").exists()

    checked(real)
    state, err = start(capsys, tmp_path, real, source, "zweiter")
    assert state == "finished", err
    assert report(real)["ergebnis"] == "bestanden"


def test_real_run_in_abflachung_workdir_is_rejected(
    capsys, tmp_path, real
):
    run_ops(real, [("assistant", AGENT), ("user", OWN)])

    state, err = start(capsys, tmp_path, real, real, "gleich")

    assert state == "rejected", err
    assert not (real / "markierung.txt").exists()
