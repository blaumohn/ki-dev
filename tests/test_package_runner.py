"""Generischer Runner: Bindungen, Konformität und Abbruchfenster."""

import json
from dataclasses import replace

import pytest

from ki_dev.flow.binding import (
    BindingError,
    OperationFailure,
    OperationSpec,
    parse_bindings,
)
from ki_dev.flow.model import FlowError, parse_flow
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.events import check_conformance
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.protocol import RUN_DOC
from tests.package_fixtures import catalog, raw_flow, text_flow


def runner(tmp_path, name="normalize", specs=None):
    flow = text_flow(name)
    operations = BoundOperations(flow.bindings, specs or catalog())
    return PackageRunner(flow, operations, RunStore(tmp_path, name))


@pytest.mark.parametrize(
    ("name", "expected"),
    [("normalize", "Hallo Welt"), ("uppercase", "  HALLO   WELT  ")],
)
def test_two_flows_share_runner_and_pattern(
    tmp_path, name, expected
):
    run = runner(tmp_path, name)
    result = run.start({"source": "  Hallo   Welt  "})
    assert result["state"] == "accepted"
    assert result["data"]["text"] == expected
    again = run.resume()
    assert again == {**result, "path": []}
    assert (
        check_conformance(run.flow, run.store.load_events(), RUN_DOC)
        == []
    )
    assert {row["region"] for row in run.store.load_events()} == {
        "ablauf",
        "operation",
        "halt",
    }


def test_review_event_routes_in_dsl(tmp_path):
    result = runner(tmp_path).start({"source": "   "})
    assert result["state"] == "rejected"
    assert result["data"]["decision"] == {"event": "empty"}


@pytest.mark.parametrize("value", [None, 42, {}, True])
def test_input_contract_fails_before_service(tmp_path, value):
    specs = catalog()
    spec = specs["text.normalize"]
    calls = []
    specs["text.normalize"] = replace(
        spec, execute=lambda x: calls.append(x)
    )
    with pytest.raises(BindingError, match="input"):
        runner(tmp_path, specs=specs).start({"source": value})
    assert calls == []


def test_unknown_service_is_rejected_before_start():
    flow = text_flow()
    with pytest.raises(BindingError, match="unbekannte Operation"):
        BoundOperations(flow.bindings, {})


@pytest.mark.parametrize(
    "change",
    [
        {"input": "source"},
        {"success": None},
        {"events": ["PASS"]},
        {"typo": True},
        {"do": "__import__('os')"},
    ],
)
def test_binding_schema_rejects_ambiguous_or_invalid_data(change):
    raw = {
        "do": "text.normalize",
        "input": ["source"],
        "output": "text",
        "success": "done",
        **change,
    }
    with pytest.raises(BindingError):
        parse_bindings({"transform": raw})


def test_unknown_result_event_is_rejected(tmp_path):
    specs = catalog()
    specs["text.review"] = replace(
        specs["text.review"],
        execute=lambda _: {"event": "invented"},
    )
    with pytest.raises(BindingError, match="output"):
        runner(tmp_path, specs=specs).start({"source": "x"})


def test_crash_after_artifact_does_not_repeat_effect(
    tmp_path, monkeypatch
):
    calls = []
    specs = catalog()
    specs["text.normalize"] = replace(
        specs["text.normalize"],
        execute=lambda x: calls.append(x) or x.strip(),
    )
    original = RunStore.write_artifact

    def crash(store, operation_id, value):
        original(store, operation_id, value)
        raise SystemExit("nach Artefakt, vor Übergang")

    with monkeypatch.context() as patch:
        patch.setattr(RunStore, "write_artifact", crash)
        with pytest.raises(SystemExit):
            runner(tmp_path, specs=specs).start({"source": " x "})
    result = runner(tmp_path, specs=specs).resume()
    assert result["state"] == "accepted"
    assert calls == [" x "]


def test_uncertain_operation_needs_reconciliation(tmp_path):
    run = runner(tmp_path)
    states = dict(run.flow.states)
    state = states["produce"]
    states["produce"] = replace(
        state,
        operations=(replace(state.operations[0], repeatable=False),),
    )
    flow = replace(run.flow, states=states)
    calls = []

    def crash(value):
        calls.append(value)
        raise SystemExit("Wirkung ohne Artefakt")

    specs = catalog()
    specs["text.normalize"] = replace(
        specs["text.normalize"], execute=crash
    )
    operations = BoundOperations(flow.bindings, specs)
    run = PackageRunner(flow, operations, run.store)
    with pytest.raises(SystemExit):
        run.start({"source": "x"})
    assert run.resume()["status"] == "uncertain"
    assert run.resume()["status"] == "uncertain"
    _assert_halt_note(
        run,
        "uncertain",
        reason=None,
        pending="op-00000001",
        command="reconcile normalize --reconcile-result DATEI",
    )
    assert calls == ["x"]
    assert run.reconcile("x")["state"] == "accepted"
    assert calls == ["x"]


def test_changed_package_cannot_resume(tmp_path):
    run = runner(tmp_path)
    run.start({"source": "x"})
    changed = replace(run.flow, name="different")
    other = PackageRunner(changed, run.operations, run.store)
    with pytest.raises(RunStoreError, match="verändert"):
        other.resume()


def test_failure_event_is_persisted_before_transition(
    tmp_path, monkeypatch
):
    raw = {
        "name": "failure",
        "start": "work",
        "final": ["rejected"],
        "vocabulary": {
            "kinds": ["machine", "final"],
            "events": ["done", "broken"],
            "operations": ["produce"],
        },
        "op": {
            "produce": {
                "do": "test.fail",
                "input": [],
                "output": "result",
                "success": "done",
            }
        },
        "state": [
            {
                "id": "work",
                "kind": "machine",
                "operation": [{"do": "produce", "failure": "broken"}],
            },
            {"id": "rejected", "kind": "final"},
        ],
        "transition": [
            {"source": "work", "target": "rejected", "event": e}
            for e in ("done", "broken")
        ],
    }
    flow = parse_flow(raw)
    calls = []

    def fail():
        calls.append(1)
        raise OperationFailure("technisch gescheitert")

    ops = BoundOperations(
        flow.bindings,
        {
            "test.fail": OperationSpec(fail, {"type": "array"}, {}),
        },
    )
    run = PackageRunner(flow, ops, RunStore(tmp_path, "failure"))
    original = RunStore.write_artifact

    def crash(store, operation_id, value):
        original(store, operation_id, value)
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(RunStore, "write_artifact", crash)
        with pytest.raises(SystemExit):
            run.start({})
    assert run.resume()["state"] == "rejected"
    assert calls == [1]


def test_pattern_override_must_name_existing_local_state():
    raw = raw_flow()
    raw["phase"][0]["operation"]["typo"] = "transform"
    with pytest.raises(FlowError, match="operation.typo"):
        parse_flow(raw)


def test_existing_run_message_names_id_and_way_on(tmp_path):
    run = runner(tmp_path)
    run.start({"source": "   "})
    with pytest.raises(RunStoreError) as raised:
        runner(tmp_path).start({"source": "   "})
    message = str(raised.value)
    assert "Lauf normalize existiert bereits" in message
    assert str(tmp_path) in message
    assert "resume" in message



def _assert_halt_note(run, status, *, reason, pending, command):
    directory = run.store.run_dir / "handoffs"
    files = list(directory.glob("*.json"))
    assert [p.name for p in files] == [
        f"rev{run.revision:06d}-{status}.json"
    ]
    path = files[0]
    expected = {
        "run_id": run.store.run_id,
        "flow": run.flow.name,
        "state": run.state,
        "status": status,
        "reason": reason,
        "pending": pending,
        "next": f"ki-dev -f {run.flow.name} {command}",
    }
    if run.data.get("bead_id"):
        expected["bead_id"] = run.data["bead_id"]
    assert json.loads(path.read_text()) == expected
    before = path.read_bytes(), path.stat().st_mtime_ns
    # Neuer Prozess, derselbe Halt: weder zweite Datei noch Ersetzen.
    resumed = PackageRunner(
        run.flow, run.operations, run.store, turns=run.turns
    )
    assert resumed.resume()["status"] == status
    assert resumed.status == status
    assert resumed.resume()["status"] == status
    assert list(directory.glob("*.json")) == files
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert not (run.store.run_dir / "handoff").exists()


def _halt_flow(event=None):
    edge = {"event": "done", "target": "end"}
    if event == "wait":
        edge["target"] = "decision"
    elif event:
        edge = {"event": "done", "on": [{"raise": {"event": event}}]}
    facts = {}
    states = {}
    if event == "wait":
        facts["decision"] = {"kind": "wait"}
        states["decision"] = {
            "enter": [{"raise": {"event": "wait"}}],
            "transitions": [{"event": "answer", "target": "end"}],
        }
    return parse_flow(
        {
            "name": "halt_test",
            "vocabulary": {
                "kinds": ["agent", "wait", "final"],
            },
            "state": {
                "work": {
                    "kind": "agent",
                    "operation": [{"do": "turn", "role": "test"}],
                },
                "end": {"kind": "final"},
                **facts,
            },
            "statechart": {
                "name": "halt_test",
                "states": {
                    "work": {
                        "initial": True,
                        "transitions": [
                            edge,
                            {"event": "answer", "target": "end"},
                            {"event": "escalation"},
                        ],
                    },
                    "end": {"final": True},
                    **states,
                },
            },
        }
    )


def test_context_stop_writes_halt_note(tmp_path):
    class Turns:
        context = 85_000

        def measure(self, _handoff):
            return {"role": "test", "context": self.context}

        def __call__(self, _handoff):
            pytest.fail("Kontextgrenze muss vor der Wirkung halten")

    flow = _halt_flow()
    turns = Turns()
    run = PackageRunner(
        flow,
        BoundOperations({}, {}),
        RunStore(tmp_path, "context"),
        turns=turns,
    )
    assert run.start({"bead_id": "x-1"})["status"] == "stopped"
    # Auch ein geänderter Grund ersetzt bei gleicher Revision nichts.
    turns.context = 90_000
    _assert_halt_note(
        run,
        "stopped",
        reason=(
            "Kontextgrenze erreicht für test: gemessen 85000 "
            ">= Grenze 80000"
        ),
        pending="op-00000001",
        command="resume context",
    )


@pytest.mark.parametrize(
    ("event", "status", "reason"),
    [
        (
            "escalation.changes_rounds_exhausted",
            "paused_interactive",
            "escalation.changes_rounds_exhausted",
        ),
        ("wait", "waiting", "decision"),
    ],
)
def test_flow_halt_writes_note(tmp_path, event, status, reason):
    flow = _halt_flow(event)
    run = PackageRunner(
        flow,
        BoundOperations({}, {}),
        RunStore(tmp_path, "flow-halt"),
        turns=lambda _: {"event": "done", "update": {}},
    )
    assert run.start({})["status"] == status
    _assert_halt_note(
        run,
        status,
        reason=reason,
        pending=None,
        command="answer flow-halt",
    )


def test_manual_awaiting_input_writes_halt_note(tmp_path):
    from ki_dev.adapter.manual import Inbox, ManualRelay
    from ki_dev.runner.dispatch import Dispatch
    from tests.executor_specs import LOCAL

    flow = _halt_flow()
    relay = ManualRelay(Inbox(tmp_path / "inbox"), "test", LOCAL)
    turns = Dispatch(
        flow,
        {None: relay},
        render=lambda _: "Bitte antworten",
        read=lambda _h, _a: ({}, "done"),
        workdir=tmp_path,
    )
    run = PackageRunner(
        flow,
        BoundOperations({}, {}),
        RunStore(tmp_path, "manual"),
        turns=turns,
    )
    assert run.start({})["status"] == "awaiting_input"
    assert len(list((tmp_path / "inbox").glob("*.input.md"))) == 1
    _assert_halt_note(
        run,
        "awaiting_input",
        reason=None,
        pending="op-00000001",
        command="resume manual",
    )


def test_finished_run_writes_no_halt_note(tmp_path):
    run = runner(tmp_path)
    assert run.start({"source": "x"})["status"] == "finished"
    assert not (run.store.run_dir / "handoffs").exists()
