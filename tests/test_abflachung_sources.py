"""Abflachung: Textabgleich gegen ältere Nachrichten anderer
Sitzungen aus den Snapshots unter ``sitzungen``
(ki-dev-ablauf-urq.19.2).

Alle Tests laden ``split_segments`` über ``import_ops`` aus dem Paket
und lesen echte Snapshot-Dateien im ``tmp_path``.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from ki_dev.handoff.package_functions import Context
from tests.abflachung_fixtures import (
    AGENT,
    MARK,
    NAME,
    OWN,
    PARAMS,
    PREFIX,
    SID,
    START,
    classes,
    of,
    ops,
    run_ops,
    write_snapshot,
)

OTHER = "bbbb2222-0000-4000-8000-000000000002"
THIRD = "cccc3333-0000-4000-8000-000000000003"
EARLIER = START - timedelta(days=1)
GLOB = "sitzungen/*.jsonl"
UNRELATED = (
    f"Am Teich zählt der {MARK} jeden Morgen die Seerosen, bevor die "
    "Enten erwachen und das Wasser mit ihren Füßen aufwühlen."
)
SHORT = "Seerosen bevor die Enten"


def other(tmp_path, messages, session_id=OTHER, start=EARLIER):
    """Snapshot einer anderen Sitzung unter ``sitzungen/``; liefert das
    Präfix ihrer Kennungen."""
    directory = tmp_path / "sitzungen"
    directory.mkdir(exist_ok=True)
    path = write_snapshot(
        directory, messages, session_id=session_id, start=start
    )
    return f"{path.stem[:9]}_{session_id[:8]}"


def segment(tmp_path, messages, *patterns):
    patterns = list(patterns or [GLOB])
    return run_ops(tmp_path, messages, sitzungen=patterns)


def counted(result):
    """Gelesene Sitzungen und gehaltene Quellen laut Bericht."""
    quellen = result["bericht"]["quellen"]
    return quellen["sitzungen"], quellen["gehalten"]


def test_pasted_agent_paragraph_of_older_session_is_foreign(tmp_path):
    prefix = other(tmp_path, [("assistant", AGENT)])

    result = segment(tmp_path, [("user", f"{AGENT}\n\n{OWN}")])

    assert classes(result, 1) == [
        ("fremdprosa", f"{prefix}#1"),
        ("eigen", None),
    ]
    assert of(result, 1)[0][0] in AGENT


@pytest.mark.parametrize("delay", [timedelta(0), timedelta(hours=1)])
def test_foreign_message_of_same_or_later_time_is_no_source(
    tmp_path, delay
):
    other(tmp_path, [("assistant", AGENT)], start=START + delay)

    result = segment(tmp_path, [("user", f"{AGENT}\n\n{OWN}")])

    assert classes(result, 1) == [("eigen", None)]


def test_hit_in_human_message_of_other_session_is_unclear(tmp_path):
    prefix = other(tmp_path, [("user", AGENT)])

    result = segment(tmp_path, [("user", f"{AGENT}\n\n{OWN}")])

    assert classes(result, 1) == [
        ("unklar", f"{prefix}#1"),
        ("eigen", None),
    ]


def test_snapshot_of_same_session_adds_no_hit(tmp_path):
    other(tmp_path, [("assistant", AGENT)], session_id=SID)

    result = segment(tmp_path, [("user", f"{AGENT}\n\n{OWN}")])

    assert classes(result, 1) == [("eigen", None)]
    assert counted(result) == (0, 0)


def test_report_names_sources_and_own_text_without_hit(tmp_path):
    other(tmp_path, [("assistant", AGENT)])

    result = segment(tmp_path, [("user", f"{AGENT}\n\n{OWN}")])

    own = of(result, 1)[1][0]
    assert own.endswith(OWN)
    report = result["bericht"]
    assert counted(result) == (1, 1)
    assert report["eigen_ohne_treffer"] == {
        "anzahl": 1,
        "zeichen": len(own),
    }
    assert MARK not in json.dumps(report, ensure_ascii=False)


def test_foreign_source_without_common_words_is_not_held(tmp_path):
    other(tmp_path, [("assistant", AGENT), ("assistant", UNRELATED)])
    other(tmp_path, [("assistant", UNRELATED)], session_id=THIRD)

    result = segment(tmp_path, [("user", f"{AGENT}\n\n{OWN}")])

    assert counted(result) == (2, 1)


def test_short_quote_holds_foreign_source_and_hits_it(tmp_path):
    prefix = other(tmp_path, [("assistant", UNRELATED)])

    result = segment(tmp_path, [("user", f"Du schriebst „{SHORT}“.")])

    assert counted(result) == (1, 1)
    assert ("fremdprosa", f"{prefix}#1") in classes(result, 1)


def test_oldest_source_wins_over_later_own_agent_message(tmp_path):
    prefix = other(tmp_path, [("assistant", AGENT)])
    other(
        tmp_path,
        [("assistant", AGENT)],
        session_id=THIRD,
        start=EARLIER + timedelta(hours=1),
    )

    result = segment(
        tmp_path, [("assistant", AGENT), ("user", f"{AGENT}\n\n{OWN}")]
    )

    assert classes(result, 2)[0] == ("fremdprosa", f"{prefix}#1")


def test_empty_sessions_keep_segments_and_count_no_sources(tmp_path):
    other(tmp_path, [("assistant", AGENT)])

    result = run_ops(tmp_path, [("user", f"{AGENT}\n\n{OWN}")])

    assert classes(result, 1) == [("eigen", None)]
    assert counted(result) == (0, 0)


def split(tmp_path, *patterns):
    return ops().split_segments(
        Context(tmp_path, {}, PARAMS | {"sitzungen": list(patterns)})
    )


def inventory(tmp_path, messages, without_time=()):
    """Bestand; ``without_time`` nennt Zeilen ohne Zeitstempel."""
    path = write_snapshot(tmp_path, messages)
    for line in without_time:
        drop_time(path, line)
    event = ops().build_inventory(
        Context(tmp_path, {}, {"snapshot": NAME})
    )
    assert event == "inventoried"


def drop_time(path, line):
    """Zeitstempel der Nachricht in Zeile ``line`` des Snapshots."""
    lines = path.read_text("utf-8").splitlines()
    record = json.loads(lines[line]) | {"timestamp": None}
    lines[line] = json.dumps(record, ensure_ascii=False)
    path.write_text("\n".join(lines) + "\n", "utf-8")


@pytest.mark.parametrize("foreign", [AGENT, UNRELATED])
def test_human_message_without_time_is_invalid(tmp_path, foreign):
    other(tmp_path, [("assistant", foreign)])
    inventory(tmp_path, [("user", f"{AGENT}\n\n{OWN}")], [1])

    event = split(tmp_path, GLOB)

    assert event == {
        "event": "invalid",
        "meldung": f"{PREFIX}#1: zeit fehlt",
    }
    assert not (tmp_path / "daten" / "abschnitte.jsonl").exists()


def test_foreign_message_without_time_is_invalid(tmp_path):
    prefix = other(tmp_path, [("assistant", AGENT), ("assistant", "x")])
    (path,) = (tmp_path / "sitzungen").iterdir()
    drop_time(path, 2)
    inventory(tmp_path, [("user", OWN)])

    event = split(tmp_path, GLOB)

    assert event == {
        "event": "invalid",
        "meldung": f"{prefix}#2: zeit fehlt",
    }


def test_own_agent_message_without_time_is_invalid(tmp_path):
    other(tmp_path, [("assistant", AGENT)])
    inventory(
        tmp_path,
        [("assistant", "Bitte."), ("user", f"{AGENT}\n\n{OWN}")],
        [1],
    )

    assert split(tmp_path, GLOB) == {
        "event": "invalid",
        "meldung": f"{PREFIX}#1: zeit fehlt",
    }
    assert not (tmp_path / "daten" / "abschnitte.jsonl").exists()


def test_time_without_zone_is_invalid(tmp_path):
    other(tmp_path, [("assistant", AGENT)])
    record = {
        "kennung": f"{PREFIX}#1",
        "rolle": "user",
        "position": 1,
        "zeit": "2026-12-13T10:01:00",
        "text": OWN,
    }
    data = tmp_path / "daten"
    data.mkdir()
    (data / "nachrichten.jsonl").write_text(
        json.dumps(record, ensure_ascii=False) + "\n", "utf-8"
    )

    assert split(tmp_path, GLOB) == {
        "event": "invalid",
        "meldung": f"{PREFIX}#1: zeit verletzt Format mit Zeitzone",
    }


def test_two_snapshots_of_one_session_count_once(tmp_path):
    other(tmp_path, [("assistant", AGENT)])
    other(
        tmp_path,
        [("assistant", AGENT)],
        start=EARLIER + timedelta(hours=1),
    )

    result = segment(tmp_path, [("user", f"{AGENT}\n\n{OWN}")])

    assert counted(result) == (1, 2)


def test_glob_without_match_is_invalid_with_field_path(tmp_path):
    other(tmp_path, [("assistant", AGENT)])
    inventory(tmp_path, [("user", OWN)])

    event = split(tmp_path, GLOB, "fehlt/*.jsonl")

    assert event == {
        "event": "invalid",
        "meldung": "params.segments.sitzungen.1: kein Snapshot",
    }
    assert not (tmp_path / "daten" / "bericht.json").exists()
