"""Generischer Runner: Bindungen, Konformität und Abbruchfenster."""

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


@pytest.mark.parametrize(
    "error", [PermissionError("/x"), ValueError("kaputt")]
)
def test_unexpected_catalog_error_stops_and_resumes(tmp_path, error):
    specs = catalog()
    original = specs["text.normalize"].execute
    calls = []

    def fail_once(value):
        calls.append(value)
        if len(calls) == 1:
            raise error
        return original(value)

    specs["text.normalize"] = replace(
        specs["text.normalize"], execute=fail_once
    )
    run = runner(tmp_path, specs=specs)
    halt = run.start({"source": "x"})
    assert halt["status"] == "stopped"
    assert halt["reason"] == f"{type(error).__name__}: {error}"
    note, = (run.store.run_dir / "handoffs").glob("*.json")
    assert halt["reason"] in note.read_text()
    assert run.resume()["state"] == "accepted"
    assert calls == ["x", "x"]
    assert (
        check_conformance(run.flow, run.store.load_events(), RUN_DOC)
        == []
    )


def review_runner(tmp_path, turns, checks="checks_passed"):
    from ki_dev.flow.model import load_flow
    from ki_dev.flow_ops.review.answers import (
        FLOW_LIMITS,
        FLOW_LIMITS_SCHEMA,
    )
    from ki_dev.flow_ops.review.model import FinalizationModel
    from tests.finalize_helpers import finalization_catalog

    flow = load_flow("implement")
    spec = OperationSpec(
        lambda _run_base: {
            "event": checks,
            "run_base": _run_base,
            "reviewed_refs": {},
            "facts": ["full_checks"],
            "report": None,
            "finding": "Prüfung fehlgeschlagen",
        },
        {"type": "array"},
        {"type": "object"},
    )
    return PackageRunner(
        flow,
        BoundOperations(flow.bindings, {
            **finalization_catalog(), "checks.preflight": spec,
            "checks.final": spec,
        }),
        RunStore(tmp_path, "review"),
        model=FinalizationModel,
        turns=turns,
        flow_limits=FLOW_LIMITS,
        flow_limits_schema=FLOW_LIMITS_SCHEMA,
    )


@pytest.mark.parametrize(
    ("limits", "cause"),
    [
        ({"changes_rounds": 2}, "changes_rounds_exhausted"),
        ({"worker_attempts": 3}, "worker_attempts_exhausted"),
    ],
)
def test_review_limits_stop_before_fourth_write(
    tmp_path, limits, cause
):
    calls = []

    def turns(handoff):
        calls.append(handoff.state)
        event = (
            "fix" if handoff.state == "implement.review" else "done"
        )
        return {"event": event, "update": {}}

    run = review_runner(tmp_path, turns)
    result = run.start({}, limits={"flow": {
        "max_failed_corrections": 10, **limits,
    }})
    assert result["status"] == "paused_interactive"
    assert result["state"] == "implement.review"
    assert result["reason"] == f"escalation.{cause}"
    assert calls.count("implement") == 1
    assert calls.count("implement.correction") == 2
    assert calls.count("implement.review") == 3
    assert result["data"]["rounds"] == 2
    assert result["data"]["attempts"] == 3
    note, = (run.store.run_dir / "handoffs").glob("*.json")
    assert cause in note.read_text()
    resumed = review_runner(tmp_path, turns)
    assert resumed.resume()["data"] == result["data"]
    assert len(calls) == 6
    assert (
        check_conformance(run.flow, run.store.load_events(), RUN_DOC)
        == []
    )


def test_human_can_correct_at_both_limits_and_answer_halt(tmp_path):
    from ki_dev.runner.protocol import AwaitingAnswer

    calls, counted = [], []
    events = iter(["correct", "done", "PASS"])

    def turns(handoff):
        calls.append(handoff.state)
        data = handoff.data
        counted.append((data["rounds"], data["attempts"]))
        if len(calls) == 1:
            return {"event": "fix", "update": {}}
        if handoff.state == "implement.decision" and len(calls) == 2:
            raise AwaitingAnswer
        return {"event": next(events), "update": {}}

    run = review_runner(tmp_path, turns)
    data = {"rounds": 2, "attempts": 3}
    result = run.start(
        data, at="implement.review",
        limits={"flow": {"changes_rounds": 2, "worker_attempts": 3}},
    )
    assert result["status"] == "paused_interactive"
    assert run.answer()["status"] == "awaiting_input"
    assert calls == ["implement.review", "implement.decision"]
    result = review_runner(tmp_path, turns).resume()
    assert result["status"] == "finished"
    assert counted[calls.index("implement.correction")] == (3, 4)
    assert result["data"]["rounds"] == result["data"]["attempts"] == 0
    assert calls.count("implement.correction") == 1


def test_preflight_repairs_share_the_worker_limit(tmp_path):
    calls = []

    def turns(handoff):
        calls.append(handoff.state)
        return {"event": "done", "update": {}}

    run = review_runner(tmp_path, turns, "checks_failed")
    result = run.start({}, limits={"flow": {"worker_attempts": 3}})
    assert result["status"] == "paused_interactive"
    assert result["state"] == "implement.preflight"
    assert result["reason"].endswith("worker_attempts_exhausted")
    assert calls == ["implement", *["implement.correction"] * 2]
    assert result["data"]["attempts"] == 3
    assert result["data"]["rounds"] == 0


def test_resume_does_not_count_open_write_twice(tmp_path):
    from ki_dev.runner.protocol import AwaitingAnswer

    calls = []

    def turns(handoff):
        calls.append(handoff.state)
        raise AwaitingAnswer

    run = review_runner(tmp_path, turns)
    first = run.start({})
    assert first["data"]["attempts"] == 1
    assert first["data"]["rounds"] == 0
    second = review_runner(tmp_path, turns).resume()
    assert second["data"] == first["data"]
    assert calls == ["implement", "implement"]
