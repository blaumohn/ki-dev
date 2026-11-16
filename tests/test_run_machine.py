"""Laufzustände und Fortsetzung über den Paket-Ausführer."""

from dataclasses import replace

import pytest

from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.protocol import AwaitingAnswer
from tests.package_fixtures import catalog
from tests.test_package_runner import runner
from tests.test_package_runner_halt import _halt_flow


def test_completed_operation_and_finished_run(tmp_path):
    run = runner(tmp_path)
    result = run.start({"source": " x "})
    assert result["status"] == "finished"
    assert result["data"]["text"] == "x"
    assert run.model.pending is None
    assert runner(tmp_path).resume()["status"] == "finished"
    with pytest.raises(RunStoreError):
        run.answer()
    with pytest.raises(RunStoreError):
        run.reconcile("x")


def test_saved_artifact_is_not_executed_again(tmp_path, monkeypatch):
    calls = []
    specs = catalog()
    specs["text.normalize"] = replace(
        specs["text.normalize"],
        execute=lambda value: calls.append(value) or value.strip(),
    )
    original = RunStore.write_artifact

    def crash(store, operation_id, value):
        original(store, operation_id, value)
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(RunStore, "write_artifact", crash)
        with pytest.raises(SystemExit):
            runner(tmp_path, specs=specs).start({"source": " x "})
    result = runner(tmp_path, specs=specs).resume()
    assert result["status"] == "finished"
    assert calls == [" x "]


@pytest.mark.parametrize("repeatable", [False, True])
def test_interrupted_operation_and_recovery(tmp_path, repeatable):
    base = runner(tmp_path)
    states = dict(base.flow.states)
    state = states["produce"]
    states["produce"] = replace(
        state,
        operations=(replace(state.operations[0],
                            repeatable=repeatable),),
    )
    flow = replace(base.flow, states=states)
    calls = []

    def execute(value):
        calls.append(value)
        if len(calls) == 1:
            raise SystemExit
        return value

    specs = catalog()
    specs["text.normalize"] = replace(
        specs["text.normalize"], execute=execute
    )

    def new_run():
        return PackageRunner(
            flow, BoundOperations(flow.bindings, specs), base.store
        )

    with pytest.raises(SystemExit):
        new_run().start({"source": "x"})
    resumed = new_run()
    result = resumed.resume()
    if repeatable:
        assert result["status"] == "finished"
        assert calls == ["x", "x"]
    else:
        assert result["status"] == "uncertain"
        assert resumed.model.pending["id"] == "op-00000001"
        assert new_run().resume()["status"] == "uncertain"
        with pytest.raises(RunStoreError):
            new_run().answer()
        assert new_run().reconcile("x")["status"] == "finished"
        assert calls == ["x"]


def test_relay_resumes_same_operation(tmp_path):
    flow = _halt_flow()
    calls = []

    def turns(handoff):
        calls.append(handoff.attempt)
        if len(calls) == 1:
            raise AwaitingAnswer
        return {"event": "done", "update": {}}

    def new_run():
        return PackageRunner(
            flow, BoundOperations({}, {}),
            RunStore(tmp_path, "relay"), turns=turns,
        )

    run = new_run()
    assert run.start({})["status"] == "awaiting_input"
    pending = dict(run.model.pending)
    with pytest.raises(RunStoreError):
        new_run().answer()
    assert new_run().resume()["status"] == "finished"
    assert calls == [pending["attempt"], pending["attempt"]]


@pytest.mark.parametrize(
    ("event", "status", "state"),
    [
        ("escalation.example", "paused_interactive", "work"),
        ("wait", "waiting", "decision"),
    ],
)
def test_flow_halt_requires_answer(tmp_path, event, status, state):
    flow = _halt_flow(event)

    def new_run():
        return PackageRunner(
            flow, BoundOperations({}, {}),
            RunStore(tmp_path, "halt"),
            turns=lambda _: {"event": "done", "update": {}},
        )

    result = new_run().start({})
    assert (result["status"], result["state"]) == (status, state)
    assert new_run().resume()["status"] == status
    with pytest.raises(RunStoreError):
        new_run().reconcile("x")
    assert new_run().answer()["status"] == "finished"


def test_unexpected_failure_stops_and_resumes(tmp_path):
    specs = catalog()
    original = specs["text.normalize"].execute
    calls = []

    def fail_once(value):
        calls.append(value)
        if len(calls) == 1:
            raise ValueError("Fehler")
        return original(value)

    specs["text.normalize"] = replace(
        specs["text.normalize"], execute=fail_once
    )
    result = runner(tmp_path, specs=specs).start({"source": "x"})
    assert result["status"] == "stopped"
    assert "Fehler" in result["reason"]
    result = runner(tmp_path, specs=specs).resume()
    assert result["status"] == "finished"
    assert calls == ["x", "x"]
