"""Erfundene Sitzungen für die Tests des Pakets abflachung."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ki_dev.adapter.executors.session_transcript import (
    SessionTranscript,
    TranscriptMessage,
)
from ki_dev.flow.model import load_flow_file
from ki_dev.flow.package import import_ops
from ki_dev.handoff.package_functions import Context
from ki_dev.session_snapshot import serialize_snapshot

PACKAGE = Path(__file__).parents[1] / "workflows" / "abflachung"
SID = "aaaa1111-0000-4000-8000-000000000001"
NAME = "261213T10_versuch_aaaa1111.jsonl"
PREFIX = "261213T10_aaaa1111"
# Markerwort: steht in jedem Testtext und nie in Bericht oder Meldung.
MARK = "Zitronenfalter"
AGENT = (
    f"Der Planer liest zuerst den Auftrag, danach prüft er jede offene "
    f"Frage gegen die Leitlinie und schreibt am Ende eine kurze Liste "
    f"der Schritte, die der Umsetzer ohne Rückfrage ausführen kann. "
    f"Die Durchlaufzeit sinkt deutlich, sagt der {MARK}."
)
SHORTENED = (
    "Der Planer liest zuerst den Auftrag, danach prüft er\n"
    "jede offene Frage gegen die Leitlinie, eine kurze Liste der\n"
    "Schritte, die der Umsetzer ohne Rückfrage ausführen kann."
)
OWN = (
    f"Ich möchte, dass jeder {MARK} im Garten bleibt, solange die "
    "Sonne scheint und der Wind nicht über die Hecke weht, denn sonst "
    "fliegen alle davon."
)
PARAMS = {
    "min_words": 18,
    "shingle_words": 6,
    "gap_words": 10,
    "quote_min_words": 3,
    "sitzungen": [],
    "dateien": [],
    "blame_timeout_s": 30,
}
START = datetime(2026, 12, 13, 10, 1, tzinfo=UTC)


def write_snapshot(
    directory: Path,
    messages,
    name: str | None = None,
    *,
    session_id: str = SID,
    start: datetime = START,
    step: timedelta = timedelta(minutes=1),
) -> Path:
    """Snapshot aus (Rolle, Text) mit Positionen ab 1; die Zeit beginnt
    bei ``start`` und wächst je Nachricht um ``step``. Ohne ``name``
    trägt der Dateiname Startstunde und sid8 von ``session_id``."""
    if name is None:
        name = f"{start:%y%m%dT%H}_versuch_{session_id[:8]}.jsonl"
    entries = tuple(
        TranscriptMessage(
            ordinal=None,
            role=role,
            text=text,
            source_line=index,
            position=index,
            timestamp=(start + (index - 1) * step).isoformat(),
        )
        for index, (role, text) in enumerate(messages, start=1)
    )
    transcript = SessionTranscript(
        agent="claude",
        session_id=session_id,
        source_digest="a" * 64,
        parser_version="t1",
        started_at=entries[0].timestamp,
        last_activity_at=entries[-1].timestamp,
        messages=entries,
        diagnostics={},
    )
    path = directory / name
    path.write_bytes(serialize_snapshot(transcript, None))
    return path


def ops():
    return import_ops(load_flow_file(PACKAGE / "abflachung.toml"))


def run_ops(tmp_path, messages, **params):
    write_snapshot(tmp_path, messages)
    inventory = ops().build_inventory(
        Context(tmp_path, {}, {"snapshot": NAME})
    )
    assert inventory == "inventoried"
    event = ops().split_segments(Context(tmp_path, {}, PARAMS | params))
    assert event == "segmented"
    return {
        name: read_jsonl(tmp_path / "daten" / f"{name}.jsonl")
        for name in ("nachrichten", "abschnitte")
    } | {
        "bericht": json.loads(
            (tmp_path / "daten" / "bericht.json").read_text("utf-8")
        )
    }


def read_jsonl(path: Path) -> list[dict]:
    lines = path.read_text("utf-8").removesuffix("\n").split("\n")
    return [json.loads(line) for line in lines]


def of(result, position):
    """Abschnitte einer Nachricht als (Text, Klasse, Stufe, Quelle,
    Vermerk)."""
    kennung = f"{PREFIX}#{position}"
    (text,) = [
        m["text"]
        for m in result["nachrichten"]
        if m["kennung"] == kennung
    ]
    return [
        (
            text[s["von"] : s["bis"]],
            s["klasse"],
            s["stufe"],
            s["quelle"],
            s.get("vermerk"),
        )
        for s in result["abschnitte"]
        if s["nachricht"] == kennung
    ]


def classes(result, position):
    return [(part[1], part[3]) for part in of(result, position)]


DELTAS = "results/accepted/**/*.json"


def place(position, von, bis):
    return {"nachricht": f"{PREFIX}#{position}", "von": von, "bis": bis}


def statement(text, stellen, **fields):
    """Aussage ohne Kennung; Vorgabe: Anforderung des Menschen."""
    return {
        "text": text,
        "art": "anforderung",
        "urheber": "mensch",
        "selbstzitat": False,
        "stellen": stellen,
        "kontext": [],
        "bezug": [],
    } | fields


def new(key, text, stellen, **fields):
    return {
        "op": "neu",
        "schluessel": key,
        "aussage": statement(text, stellen, **fields),
    }


def delta(position, *operationen):
    return {
        "nachricht": f"{PREFIX}#{position}",
        "operationen": list(operationen),
    }


def write_deltas(directory: Path, **deltas) -> None:
    """Deltas als ``results/accepted/NAME.json``."""
    target = directory / "results" / "accepted"
    target.mkdir(parents=True, exist_ok=True)
    for name, content in deltas.items():
        (target / f"{name}.json").write_text(
            json.dumps(content, ensure_ascii=False), "utf-8"
        )


def build_state(directory: Path, pattern: str = DELTAS):
    return ops().build_state(
        Context(directory, {}, {"deltas": pattern})
    )


def stand_files(directory: Path) -> tuple[bytes, bytes]:
    data = directory / "daten"
    return (
        (data / "stand.json").read_bytes(),
        (data / "stand.md").read_bytes(),
    )
