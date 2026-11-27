"""Codex-Sitzungssummen werden nach Resume nur als Differenz gebucht."""

import json
from copy import deepcopy
from dataclasses import asdict, replace

import pytest

from ki_dev.adapter.executors import (
    CodexCliAdapter,
    TurnResult,
    TurnStatus,
)
from ki_dev.codex_usage import attach_codex_baseline
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.history import status_document
from ki_dev.runner.safety import SafetyLimits, SafetyStop
from ki_dev.usage import CounterScope
from ki_dev.usage_accounting import (
    UsageAttribution,
    UsagePurpose,
    observation,
)
from tests.executors.conftest import FakeRunner
from tests.test_codex_rollout_usage import request

# Nur Zahlenfelder aus den im Auftrag materialisierten CLI-Belegen.
SESSION_TOTALS = (
    {
        "input_tokens": 967276,
        "cached_input_tokens": 892800,
        "output_tokens": 6887,
    },
    {
        "input_tokens": 3094710,
        "cached_input_tokens": 2985600,
        "output_tokens": 15128,
    },
    {
        "input_tokens": 3580002,
        "cached_input_tokens": 3465984,
        "output_tokens": 15526,
    },
    {
        "input_tokens": 419215,
        "cached_input_tokens": 345216,
        "output_tokens": 2808,
    },
)


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "ki_dev.adapter.executors.codex_cli._sessions_root",
        lambda: tmp_path / "sessions",
    )
    times = iter(range(1, 100))
    monkeypatch.setattr(
        "ki_dev.adapter.executors.codex_cli.time", lambda: next(times)
    )
    store = RunStore(tmp_path / "runs", "resume")
    store.initialize({
        "package": "flow", "safety_limits": asdict(SafetyLimits()),
    })
    return CallLedger(store)


def _book(
    ledger, raw, *, session="session-1", resumed=False, failed=False
):
    events = [
        {"type": "thread.started", "thread_id": session},
        {
            "type": "item.completed",
            "item": {"type": "agent_message", "text": "{}"},
        },
        {"type": "turn.completed", "usage": raw},
    ]
    result = TurnResult(
        TurnStatus.NONZERO_EXIT if failed else TurnStatus.OK,
        1 if failed else 0,
        "\n".join(map(json.dumps, events)),
        "",
        (),
        1.0,
    )
    adapter = CodexCliAdapter(runner=FakeRunner(result))
    call_id = f"call-{len(ledger.usage_report().calls) + 1}"
    attribution = UsageAttribution(
        "bead",
        "revision",
        "family",
        "revision",
        "role",
        UsagePurpose.IMPLEMENTATION,
        session,
    )
    ledger.reserve(
        call_id, "role", True, adapter.name, attribution=attribution
    )
    turn = adapter.send_turn(
        request(ledger.store.root, session if resumed else None)
    )
    assert turn.usage_event is not None
    ledger.record_usage(
        call_id, turn.usage_event, f"turn:{call_id}", summary=True
    )
    ledger.finish(call_id, turn, None)
    return call_id, turn


def _raw(amount):
    return {
        "input_tokens": amount,
        "cached_input_tokens": 0,
        "output_tokens": 0,
    }


@pytest.mark.parametrize("failed", [False, True])
def test_resume_charges_only_increment_and_persists_baseline(
    ledger, failed
):
    _book(ledger, _raw(100))
    # Neu geöffnete Bilanz: der vorherige Stand kommt aus der Ablage.
    ledger = CallLedger(RunStore(ledger.store.root, "resume"))
    call_id, turn = _book(
        ledger, _raw(150), resumed=True, failed=failed
    )
    assert (
        turn.usage_event.counter_scope
        is CounterScope.CUMULATIVE_SESSION
    )
    report = ledger.usage_report()
    assert report.fresh == 150
    assert [call.fresh for call in report.calls] == [100, 50]
    assert report.complete
    (record,) = ledger.store.load_usage(call_id)
    assert record["baseline"]["tokens"]["fresh_input"] == 100
    assert record["baseline"]["session_id"] == "session-1"
    ledger.record_usage(
        call_id, turn.usage_event, f"turn:{call_id}", summary=True
    )
    assert ledger.usage_report() == report


def test_first_turn_of_new_session_keeps_full_usage(ledger):
    _, turn = _book(ledger, _raw(100))
    assert turn.usage_event.counter_scope is CounterScope.CALL_TOTAL
    assert ledger.usage_report().fresh == 100
    assert ledger.usage_report().complete


def test_resume_without_same_session_baseline_is_a_gap(ledger):
    _book(ledger, _raw(100), session="other-session")
    _book(ledger, _raw(150), resumed=True)
    report = ledger.usage_report()
    assert report.fresh == 100
    assert report.calls[-1].fresh == 0
    assert "counter_baseline_unknown" in report.calls[-1].gaps
    with pytest.raises(SafetyStop, match="counter_baseline_unknown"):
        ledger.reserve(
            "call-next",
            "role",
            True,
            "codex-cli",
            limits=SafetyLimits(),
        )


def test_regressing_counter_is_not_charged_as_raw_sum(ledger):
    _book(ledger, _raw(100))
    _book(ledger, _raw(90), resumed=True)
    report = ledger.usage_report()
    assert report.fresh == 100
    assert "counter_reset" in report.calls[-1].gaps


def test_status_uses_materialized_session_totals(ledger):
    for index, raw in enumerate(SESSION_TOTALS):
        _book(
            ledger,
            raw,
            resumed=index in (1, 2),
            session="review-session" if index == 3 else "session-1",
        )
    ledger.store.save_record(
        {
            "flow": "flow",
            "digest": "digest",
            "machine": {},
            "pending": None,
            "data": {},
            "limits": {},
            "halt_reason": None,
            "revision": 0,
            "line": 0,
            "attempts": 0,
            "max_steps": 10,
            "status": "running",
            "state": "active",
        }
    )
    status = status_document(RunStore(ledger.store.root, "resume"))
    assert status["usage"]["tokens"] == 206351
    assert status["usage"]["gaps"] == []
    assert ledger.usage_report().calls[2].counts["cache_read"] == 480384


def test_timeout_delta_is_not_used_as_a_session_total(ledger):
    _, first = _book(ledger, _raw(100))
    ledger.reserve("call-2", "role", True, "codex-cli")
    usage = {**first.usage, "input_tokens": 10}
    event = replace(
        first.usage_event,
        source="codex_rollout",
        event_time=1.5,
        observed_at=1.5,
        tokens=replace(first.usage_event.tokens, fresh_input=10),
    )
    ledger.record_usage("call-2", event, "turn:call-2", summary=True)
    ledger.finish("call-2", replace(first, usage=usage), None)
    _book(ledger, _raw(150), resumed=True)
    report = ledger.usage_report()
    assert report.fresh == 110
    assert "counter_baseline_unknown" in report.calls[-1].gaps


@pytest.mark.parametrize(
    ("path", "invalid"),
    [
        (("event", "tokens", "fresh_input"), -10),
        (("event", "tokens", "cache_read"), -10),
        (("event", "tokens", "output"), float("nan")),
        (("event", "tokens", "fresh_input"), float("inf")),
        (("event", "tokens", "cache_creation"), True),
        (("event", "tokens", "fresh_input"), "GEHEIMER_WERT"),
        (("event", "event_time"), float("nan")),
        (("event", "event_time"), float("inf")),
        (("event", "observed_at"), -float("inf")),
        (("event", "tokens"), None),
        (("event", "tokens"), {}),
        (("event",), {}),
        (("summary",), "GEHEIMER_WERT"),
    ],
)
def test_invalid_predecessor_from_other_run_is_rejected(
    ledger, path, invalid
):
    other_store = RunStore(ledger.store.root, "predecessor")
    other_store.initialize({"safety_limits": asdict(SafetyLimits())})
    other = CallLedger(other_store)
    call_id, first = _book(other, _raw(100))
    (old,) = other_store.load_usage(call_id)
    current = observation(
        replace(
            first.usage_event,
            counter_scope=CounterScope.CUMULATIVE_SESSION,
            event_time=2,
            observed_at=2,
            tokens=replace(first.usage_event.tokens, fresh_input=150),
        ),
        "turn:current",
        summary=True,
    )
    damaged = deepcopy(old)
    target = damaged
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = invalid
    # Auch Dictionaries im Speicher durchlaufen denselben Vertrag.
    with pytest.raises(ValueError, match="Verbrauchsbeleg") as error:
        attach_codex_baseline(current, [damaged])
    assert ".".join(path) in str(error.value)
    assert "GEHEIMER_WERT" not in str(error.value)

    (evidence,) = (other_store.run_dir / "usage" / call_id).glob(
        "*.json"
    )
    evidence.write_text(json.dumps(damaged), encoding="utf-8")
    with pytest.raises(ValueError, match="Verbrauchsbeleg") as error:
        _book(ledger, _raw(150), resumed=True)
    assert ".".join(path) in str(error.value)
    assert "GEHEIMER_WERT" not in str(error.value)
    assert ledger.store.load_usage("call-1") == []
    report = ledger.usage_report()
    assert report.fresh == 0
    assert not report.complete


def test_missing_predecessor_field_is_rejected_before_selection(ledger):
    other_store = RunStore(ledger.store.root, "predecessor")
    other_store.initialize({"safety_limits": asdict(SafetyLimits())})
    call_id, _ = _book(CallLedger(other_store), _raw(100))
    (damaged,) = other_store.load_usage(call_id)
    del damaged["event"]["tokens"]["fresh_input"]
    (evidence,) = (other_store.run_dir / "usage" / call_id).glob(
        "*.json"
    )
    evidence.write_text(json.dumps(damaged), encoding="utf-8")
    with pytest.raises(ValueError, match=r"event.tokens: required"):
        _book(ledger, _raw(150), resumed=True)
    assert ledger.store.load_usage("call-1") == []
    assert ledger.usage_report().fresh == 0
