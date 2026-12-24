"""Halt-Notizen des generischen Paket-Ausführers."""

import json
from dataclasses import replace

import pytest

from ki_dev.flow.model import parse_flow
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.history import status_document
from ki_dev.runner.package import PackageRunner
from tests.package_fixtures import catalog
from tests.test_package_runner import runner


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
        command="resume normalize --reconcile-result DATEI",
        unchanged="resume normalize --abandon-interrupted",
    )
    assert calls == ["x"]
    assert run.reconcile("x")["state"] == "accepted"
    assert calls == ["x"]


def _assert_halt_note(
    run, status, *, reason, pending, command, unchanged=None,
):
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
    if unchanged is not None:
        expected["next_unchanged"] = (
            f"ki-dev -f {run.flow.name} {unchanged}"
        )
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
            "roles": {"test": {"beads": "none", "worktree": "write"}},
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
    # Der Test setzt zweimal fort; die Rolle darf weiter pausieren.
    result = run.start(
        {"bead_id": "x-1"},
        limits={"role": {"test": {"max_context_pauses": 5}}},
    )
    assert result["status"] == "context_paused"
    # Auch ein geänderter Grund ersetzt bei gleicher Revision nichts.
    turns.context = 90_000
    _assert_halt_note(
        run,
        "context_paused",
        reason=(
            "Kontextgrenze erreicht für test: gemessen 85000 "
            ">= Grenze 80000 "
            "(Profil: limits.role.test.max_context_tokens = 80000)"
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
        command="resume flow-halt --answer ANTWORT_JSON",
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
        workdir=tmp_path, store=RunStore(tmp_path, "manual"),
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
        command="resume manual --answer ANTWORT_JSON",
    )


def test_finished_run_writes_no_halt_note(tmp_path):
    run = runner(tmp_path)
    assert run.start({"source": "x"})["status"] == "finished"
    assert not (run.store.run_dir / "handoffs").exists()


def test_aborted_repeatable_operation_runs_again(tmp_path):
    run = runner(tmp_path)
    calls = []
    normalize = catalog()["text.normalize"]

    def crash(value):
        calls.append(value)
        if len(calls) == 1:
            raise KeyboardInterrupt()
        return normalize.execute(value)

    specs = catalog()
    specs["text.normalize"] = replace(normalize, execute=crash)
    operations = BoundOperations(run.flow.bindings, specs)
    run = PackageRunner(run.flow, operations, run.store)
    with pytest.raises(KeyboardInterrupt):
        run.start({"source": "x"})
    status = status_document(run.store)
    assert status["status"] == "aborted"
    assert status["next"] == "ki-dev -f normalize resume normalize"
    assert run.store.load_record()["status"] == "running"

    resumed = PackageRunner(run.flow, operations, run.store)
    assert resumed.resume()["state"] == "accepted"
    assert calls == ["x", "x"]
    assert status_document(run.store)["status"] == "finished"
