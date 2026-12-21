"""Zwei Phasen in einem Ablauf: Verkettung über ``next``, Zähler je
Phase, Sitzung je Rolle."""

from __future__ import annotations

import copy
import json
import re
from functools import partial
from pathlib import Path

import pytest

from ki_dev.adapter.executors import Effort
from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.flow.model import (
    FlowError,
    load_flow,
    load_flow_file,
    parse_flow,
)
from ki_dev.flow.pattern_inputs import PatternError
from ki_dev.flow_ops.review.model import ReviewModel
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.package import PackageRunner
from tests.agent_session_factory import agent_session
from tests.executor_specs import LOCAL
from tests.two_phase_fixtures import two_phase_flow, two_phase_raw

REPO = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("source", "event", "target"),
    [
        ("materialize.review", "PASS", "second"),
        ("materialize.decision", "accept", "second"),
        ("second.review", "PASS", "finished"),
        ("second.decision", "accept", "finished"),
    ],
)
def test_phase_exits_lead_to_next_and_reset_counters(
    source, event, target
):
    (edge,) = two_phase_flow().candidates(source, event)
    assert edge.target == target
    assert "reset_review_counters" in edge.actions


@pytest.mark.parametrize(
    ("name", "source", "event"),
    [
        ("implement", "implement.integrate", "integrated"),
        ("implement", "implement.decision", "accept"),
        ("investigate", "investigate.review", "PASS"),
    ],
)
def test_shipped_edges_to_next_reset_counters(name, source, event):
    (edge,) = load_flow(name).candidates(source, event)
    assert edge.target == "finished"
    assert "reset_review_counters" in edge.actions


def test_pass_into_finalization_keeps_the_counters():
    """``review --PASS-->`` bleibt in derselben Phase."""
    for edge in load_flow("implement").candidates(
        "implement.review", "PASS"
    ):
        assert "reset_review_counters" not in edge.actions


@pytest.mark.parametrize("target", ["finished", "second", "source"])
def test_next_names_a_phase_or_a_top_level_state(target):
    raw = two_phase_raw()
    raw["phase"][0]["next"] = target
    flow = parse_flow(raw)
    (edge,) = flow.candidates("materialize.review", "PASS")
    assert edge.target == target


@pytest.mark.parametrize(
    "target", ["nirgends", "second.review", "review"]
)
def test_unknown_next_is_a_pattern_error(target):
    raw = two_phase_raw()
    raw["phase"][0]["next"] = target
    message = (
        f"materialize.toml: phase.0 (materialize).next: {target} ist "
        "weder Phase noch Zustand des Ablaufs"
    )
    with pytest.raises(FlowError, match=re.escape(message)) as error:
        parse_flow(raw)
    assert isinstance(error.value.__cause__, PatternError)


SHIPPED_FLOWS = [
    *sorted((REPO / "src/ki_dev/flow").glob("*.toml")),
    *sorted((REPO / "workflows").glob("*/*.toml")),
]


@pytest.mark.parametrize(
    "path", SHIPPED_FLOWS, ids=lambda p: str(p.relative_to(REPO))
)
def test_shipped_flows_load(path):
    assert load_flow_file(path).states


def test_reset_review_counters_keeps_run_data():
    data = {
        "rounds": 3, "attempts": 4, "failed_corrections": 2,
        "fix_refs": ["AC1", "AC1"], "write_authorized": True,
        "run_base": "abc", "facts": ["full_checks"],
        "verdict": {"event": "fix"}, "escalation_detail": "Befund",
    }
    model = ReviewModel(None, copy.deepcopy(data))
    model.reset_review_counters()
    del data["write_authorized"]
    assert model.data == {
        **data, "rounds": 0, "attempts": 0, "failed_corrections": 0,
        "fix_refs": [],
    }


class Scripted:
    """Executor: antwortet je Zustand mit den vorgegebenen Ereignissen,
    legt Sitzungen an und merkt sich die übergebene Sitzungs-ID."""

    name = "fake"
    answer_schema_cached = False

    def __init__(self, role, script, calls):
        self.role = role
        self.script = script
        self.calls = calls
        self.created = 0

    def send_turn(self, request):
        _, state, attempt = request.message.split()
        self.calls.append((state, self.role, request.session_id))
        session = request.session_id
        if session is None:
            self.created += 1
            session = f"{self.role}-{self.created}"
        event = self.script[state].pop(0)
        answer = json.dumps({"attempt": attempt, "event": event})
        return TurnResult(
            TurnStatus.OK, 0, answer, "", (), 0.0, session_id=session
        )


def _read(handoff, answer):
    value = json.loads(answer)
    assert value["attempt"] == handoff.attempt
    event = value["event"]
    verdict = {"event": event, "detail": "Befund"}
    if handoff.state.endswith(".review"):
        return {"verdict": verdict}, event
    return {}, event


def _recording_model(resets):
    """Echtes ``ReviewModel``, das die Daten vor und nach jedem
    Zurücksetzen festhält, also beim Eintritt in die Folgephase."""

    class Recording(ReviewModel):
        def reset_review_counters(self):
            before = copy.deepcopy(self.data)
            super().reset_review_counters()
            resets.append((before, copy.deepcopy(self.data)))

    return Recording


def _run(tmp_path, script, own_roles=False, limits=None):
    """Lauf über beide Phasen; liefert Ergebnis, Aufrufe, Daten je
    Zurücksetzen und den Laufspeicher."""
    flow = two_phase_flow(own_roles=own_roles)
    return run_flow(flow, tmp_path, script, limits)


def run_flow(flow, tmp_path, script, limits=None):
    """Wie :func:`_run` für einen beliebigen geladenen Ablauf."""
    store = RunStore(tmp_path, "two")
    calls, resets = [], []
    roles = {
        role: agent_session(
            Scripted(role, script, calls), None, "m", Effort.LOW,
            spec=LOCAL,
            on_session=partial(store.save_session, role, LOCAL.name),
        )
        for role in flow.roles
    }
    turns = Dispatch(
        flow,
        roles,
        render=lambda h: f"Übergabe {h.state} {h.attempt}",
        read=_read,
        workdir=tmp_path,
        store=store,
    )
    run = PackageRunner(
        flow,
        BoundOperations(flow.bindings, {}),
        store,
        model=_recording_model(resets),
        turns=turns,
    )
    result = run.start({}, limits={"flow": limits or {}})
    return result, calls, resets, store


def _script(first_fixes=1, second_fixes=0):
    script = {}
    for phase, fixes in (("materialize", first_fixes),
                         ("second", second_fixes)):
        script[phase] = ["done"]
        script[f"{phase}.correction"] = ["done"] * fixes
        script[f"{phase}.review"] = ["fix"] * fixes + ["PASS"]
    return script


def test_second_phase_starts_with_fresh_counters(tmp_path):
    result, calls, resets, _ = _run(tmp_path, _script())

    assert result["status"] == result["state"] == "finished"
    assert [state for state, _, _ in calls] == [
        "materialize", "materialize.review", "materialize.correction",
        "materialize.review", "second", "second.review",
    ]
    before, entered = resets[0]
    assert (before["rounds"], before["attempts"]) == (1, 2)
    assert before["failed_corrections"] == 1
    assert (
        entered["rounds"], entered["attempts"],
        entered["failed_corrections"], entered["fix_refs"],
    ) == (0, 0, 0, [])


def test_second_phase_gets_all_correction_rounds(tmp_path):
    """Phase 1 verbraucht ``changes_rounds - 1`` Runden; Phase 2 hat
    wieder alle, auch die zweite, die ohne Zurücksetzen fehlte."""
    result, calls, _, _ = _run(
        tmp_path,
        _script(first_fixes=1, second_fixes=2),
        limits={"changes_rounds": 2, "max_failed_corrections": 10},
    )

    assert result["status"] == result["state"] == "finished"
    assert [s for s, _, _ in calls].count("second.correction") == 2


def _sessions(calls, role):
    return [(state, sid) for state, name, sid in calls if name == role]


def test_same_role_continues_the_session_of_the_first_phase(tmp_path):
    _, calls, _, store = _run(tmp_path, _script())

    assert _sessions(calls, "worker") == [
        ("materialize", None),
        ("materialize.correction", "worker-1"),
        ("second", "worker-1"),
    ]
    assert store.load_session("worker", LOCAL.name) == "worker-1"


def test_own_role_starts_without_session(tmp_path):
    _, calls, _, store = _run(tmp_path, _script(), own_roles=True)

    assert _sessions(calls, "worker") == [
        ("materialize", None),
        ("materialize.correction", "worker-1"),
    ]
    assert _sessions(calls, "second_worker") == [("second", None)]
    assert _sessions(calls, "second_review") == [
        ("second.review", None)
    ]
    assert store.load_session("worker", LOCAL.name) == "worker-1"
    assert store.load_session(
        "second_worker", LOCAL.name
    ) == "second_worker-1"
    files = {p.name for p in (store.run_dir / "sessions").iterdir()}
    assert {"worker.json", "second_worker.json"} <= files
