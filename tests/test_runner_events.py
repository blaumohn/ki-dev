"""Ereignisprotokoll je Übergang: Schema, Idempotenz, Konformität je
Region (Ablauf gegen das Paket, Lauf gegen runner/run.toml)."""

from __future__ import annotations

import pytest

from ki_dev.flow.model import Transition, load_flow
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.events import (
    EventLogError,
    check_conformance,
    event_record,
    run_event_record,
    validate_record,
)
from ki_dev.runner.protocol import RUN_DOC

IMPLEMENT = load_flow("implement")


def _record(**fields) -> dict[str, object]:
    (transition,) = IMPLEMENT.candidates("implement", "done")
    record = event_record(
        line=1,
        seq=1,
        ts="2026-10-08T09:00:00+00:00",
        flow=IMPLEMENT,
        run_id="r-1",
        transition=transition,
        target=transition.target,
        adapter="ki-dev",
    )
    return {**record, **fields}


def test_replayed_transition_is_not_written_twice(tmp_path):
    store = RunStore(tmp_path, "r-1")
    assert store.append_event(_record()) is True
    assert store.append_event(_record()) is False
    assert len(store.load_events()) == 1


def test_second_writer_leaves_record_and_events_intact(tmp_path):
    store = RunStore(tmp_path, "r-1")
    contender = RunStore(tmp_path, store.run_id)
    record = {"state": "implement.preflight", "revision": 1}
    event = _record()
    with store.acquire_writer():
        store.save_record(record)
        assert store.append_event(event)

        with (
            pytest.raises(RunStoreError, match="Lauf r-1 .*bereits"),
            contender.acquire_writer(),
        ):
            pass

        assert contender.load_record() == record
        assert contender.load_events() == [event]


def test_conformance_names_undeclared_edges_and_gaps():
    bogus = _record(event="PASS", target="finished")
    gap = _record(seq=2, state="implement.review")
    problems = check_conformance(IMPLEMENT, [bogus, gap])
    assert problems == [
        "0: keine Kante implement --PASS--> finished",
        "1: beginnt in implement.review, vorher endete finished",
        "1: keine Kante implement.review --done--> implement.preflight",
    ]


def _run_row(line: int, state: str, event: str, target: str):
    return run_event_record(
        line=line,
        seq=0,
        ts="2026-10-08T09:00:00+00:00",
        run_id="r-1",
        region="operation",
        transition=Transition(source=state, event=event, target=target),
    )


def test_conformance_checks_each_region_against_its_definition():
    """Eine Zeile des Laufs passt nicht zum Ablauf, aber zu run.toml;
    jede Region hat ihre eigene Kette."""
    rows = [
        _record(),
        _run_row(2, "idle", "hold", "prepared"),
        _run_row(3, "prepared", "PASS", "idle"),
        _run_row(4, "started", "artifact_saved", "idle"),
    ]
    assert check_conformance(IMPLEMENT, rows, RUN_DOC) == [
        "2: keine Kante prepared --PASS--> idle",
        "3: beginnt in started, vorher endete idle",
    ]
    assert check_conformance(IMPLEMENT, rows) == [
        "1: Region operation ohne Definition",
    ]


def test_region_edge_counts_for_its_inner_states():
    """``failed`` deklariert die Region selbst: die Zeile beginnt dort,
    in einem Vorfahren des vorigen Zielzustands."""
    rows = [
        _run_row(1, "idle", "hold", "prepared"),
        _run_row(2, "operation", "failed", "idle"),
    ]
    assert check_conformance(IMPLEMENT, rows, RUN_DOC) == []


@pytest.mark.parametrize(
    ("change", "path"),
    [
        ({"line": 0}, "line: minimum"),
        ({"extra": 1}, "$: additionalProperties"),
        ({"adapter": ""}, "adapter: minLength"),
    ],
)
def test_schema_names_the_field(change, path):
    with pytest.raises(EventLogError) as excinfo:
        validate_record(_record(**change))
    assert str(excinfo.value) == path
