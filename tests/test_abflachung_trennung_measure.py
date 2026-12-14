"""Ablauf trennung (ki-dev-ablauf-urq.13): Zahlen der Messung M1 an
gezielt geschnittenen Abschnitten und Pfade der Markierung im Text."""

from __future__ import annotations

import importlib

from ki_dev.flow.model import load_flow_file
from ki_dev.flow.package import import_ops
from ki_dev.handoff.package_functions import Context
from tests.abflachung_fixtures import OWN, PACKAGE, PREFIX, run_ops

FLOW = load_flow_file(PACKAGE / "trennung.toml")
DEFAULTS = {name: op.params for name, op in FLOW.bindings.items()}
FIRST = f"{PREFIX}#1"
SECOND = f"{PREFIX}#2"
# Ohne Leerraum: A 0-3, B 4-7, C 8-11, D 12-15 (Codepunkte je +1
# nach jedem Leerzeichen).
TEXT_1 = "AAAA BBBB CCCC DDDD"
# Ohne Leerraum: X 0-3, Y 4-7, Z 8-11.
TEXT_2 = "XXXX YYYY ZZZZ"


def ops():
    return import_ops(FLOW)


def measure(*args):
    module = importlib.import_module(f"{ops().__package__}.measure")
    return module.measure(*args)


def segment(nachricht, von, bis, klasse, vermerk=None):
    found = {
        "nachricht": nachricht,
        "von": von,
        "bis": bis,
        "klasse": klasse,
        "stufe": 1,
        "quelle": None,
    }
    return found | ({"vermerk": vermerk} if vermerk else {})


def cut_report():
    """Gold: B und C fremd, Y Selbstzitat. Werkzeug: „AAAA BB“ eigen,
    der Rest von B und C fremdprosa, D unklar; X und Y eigen, Z eigen
    mit Vermerk selbstzitat."""
    messages = [
        {
            "kennung": FIRST,
            "rolle": "user",
            "position": 1,
            "zeit": None,
            "text": TEXT_1,
        },
        {
            "kennung": SECOND,
            "rolle": "user",
            "position": 2,
            "zeit": None,
            "text": TEXT_2,
        },
    ]
    gold = [
        {"kennung": FIRST, "fremd": [[5, 14]], "selbstzitat": []},
        {"kennung": SECOND, "fremd": [], "selbstzitat": [[5, 9]]},
    ]
    segments = [
        segment(FIRST, 0, 7, "eigen"),
        segment(FIRST, 7, 15, "fremdprosa"),
        segment(FIRST, 15, 19, "unklar"),
        segment(SECOND, 0, 10, "eigen"),
        segment(SECOND, 10, 14, "eigen", "selbstzitat"),
    ]
    return measure(
        messages, gold, segments, DEFAULTS["measure"], "abschnitte"
    )


def test_cut_segments_give_expected_numbers():
    total = cut_report()["gesamt"]

    assert total["zeichen"] == 28
    # „BB“ fremd als eigen: eine Stelle, kürzer als ein Satz.
    assert total["fremd_als_eigen"] == {
        "anzahl": 0,
        "stellen": 1,
        "zeichen": 2,
    }
    assert total["ausbeute"] == {
        "zeichen": 20,
        "erkannt": 16,
        "anteil": 0.8,
    }
    assert total["selbstzitate"] == {
        "anzahl": 1,
        "zeichen": 4,
        "erkannt": 4,
        "ausbeute": 1.0,
    }
    assert total["anteil_unklar"] == 4 / 28


def test_boundary_distances_against_tool_boundaries():
    """Fremd: Gold-Grenzen 4 und 12, Werkzeug-Grenze 6 → 2 und 6.
    Selbstzitat: Gold-Grenzen 4 und 8, Vermerk-Grenze 8 → 4 und 0."""
    result = cut_report()

    distances = result["gesamt"]["grenzabstand"]
    assert distances["fremd"] == {
        "grenzen": 2,
        "median": 4,
        "hoechstwert": 6,
        "ohne_gegenstueck": 0,
    }
    assert distances["selbstzitat"] == {
        "grenzen": 2,
        "median": 2,
        "hoechstwert": 4,
        "ohne_gegenstueck": 0,
    }
    second = result["nachrichten"][SECOND]["grenzabstand"]["fremd"]
    assert second == {
        "grenzen": 0,
        "median": None,
        "hoechstwert": None,
        "ohne_gegenstueck": 0,
    }


def test_yield_at_threshold_passes():
    assert cut_report()["ergebnis"] == "bestanden"


def test_paths_of_marking_in_message_still_give_template(tmp_path):
    """Nur die Markierzeichen sperren die Vorlage, nicht Vorlagename
    oder Pfad von abflachung."""
    source = tmp_path / "abflachung"
    source.mkdir()
    text = f"{OWN} Siehe markierung.txt und {source}/daten."
    run_ops(source, [("user", text)])
    work = tmp_path / "trennung"
    work.mkdir()
    values = DEFAULTS["template"] | {"abflachung": str(source)}

    event = ops().write_template(Context(work, {}, values))

    assert event["event"] == "written"
    assert text in (work / "markierung.txt").read_text("utf-8")
