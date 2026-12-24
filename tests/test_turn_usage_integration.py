"""wu0.3/AC6: Offline-CLI → Adapter → Dispatch → persistierte Bilanz.

Der gepruefte Turn nutzt einen echten Adapter mit lokaler Fake-CLI.
Kontext-/Kontingentmessung und die Gegenrolle sind Doubles.
UsageEvent, Normalisierung und Ledger werden nicht vorgegeben.
"""

from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from ki_dev.adapter.executors import (
    ClaudeCliAdapter,
    CodexCliAdapter,
    Effort,
)
from ki_dev.adapter.executors.contract import (
    ContextMeasurement,
    ContextStatus,
)
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.adapter.mock import MockAnswers
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.limits import limit_reasons
from ki_dev.runner.safety import SafetyLimits, SafetyStop
from ki_dev.usage import CounterScope, TokenCounts, UsageStatus
from tests.agent_session_factory import agent_session
from tests.executor_specs import LOCAL, spec_for
from tests.executors.usage_fakes import (
    claude_assistant_event,
    claude_init_event,
    claude_result_event,
    rounds_with_unreadable_last,
    three_rounds,
    write_usage_cli,
)
from tests.test_runner_dispatch import _answer
from tests.test_runner_dispatch_budget import _booked_runner


@pytest.mark.parametrize(
    ("provider", "adapter_type", "expected_tokens"),
    [
        ("claude", ClaudeCliAdapter, TokenCounts(10, 500, 30, 20)),
        ("codex", CodexCliAdapter, TokenCounts(100, 900, 0, 50)),
    ],
    ids=["claude", "codex"],
)
@pytest.mark.parametrize("role", ["worker", "review"])
@pytest.mark.parametrize("failed", [False, True])
def test_cli_turn_records_usage_once_through_agent_and_ledger(
    tmp_path,
    monkeypatch,
    provider,
    adapter_type,
    expected_tokens,
    role,
    failed,
):
    attempt = "b:1" if role == "worker" else "b:2"
    answer = json.dumps({
        "attempt": attempt,
        "event": "done" if role == "worker" else "PASS",
    })
    if provider == "claude":
        output = json.dumps(claude_result_event(
            subtype="error_max_turns" if failed else "success",
            is_error=failed,
            result=answer,
        ))
    else:
        output = "\n".join(json.dumps(event) for event in [
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": answer},
            },
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 1000,
                    "cached_input_tokens": 900,
                    "output_tokens": 50,
                },
            },
        ])
    executable, trace = write_usage_cli(
        tmp_path,
        provider,
        adapter_type.cli_version_pin,
        output,
        exit_code=7 if failed else 0,
    )
    adapter = adapter_type(executable=str(executable))
    _stub_measurements(monkeypatch, adapter)
    agent = agent_session(
        adapter, role, "model", Effort.LOW, spec=spec_for(adapter)
    )
    agents = {
        "worker": (
            agent if role == "worker"
            else MockAnswers(LOCAL, [_answer("done")])
        ),
        "review": (
            agent if role == "review"
            else MockAnswers(LOCAL, [_answer("PASS")])
        ),
    }
    run = _booked_runner(tmp_path, agents)
    result = run.start({})
    assert result["status"] == (
        "paused_interactive" if failed else "finished"
    ), result.get("reason")
    assert trace.read_text().splitlines().count("turn") == 1
    store = RunStore(tmp_path, "b")
    report = CallLedger(store).usage_report()
    # Codex setzt hier ausdrücklich eine schon bestehende Sitzung fort.
    # Ohne belegten Vorstand bleibt die Rohsumme ungebucht.
    missing_baseline = provider == "codex"
    assert report.total == (
        0 if missing_baseline else expected_tokens.total
    )
    recorded = [call for call in report.calls if call.evidence_refs]
    assert len(recorded) == 1
    call = recorded[0]
    expected_counts = {
        "fresh_input": expected_tokens.fresh_input,
        "cache_read": expected_tokens.cache_read,
        "cache_creation": expected_tokens.cache_creation,
        "output": expected_tokens.output,
    }
    assert call.counts == (
        dict.fromkeys(expected_counts, 0)
        if missing_baseline else expected_counts
    )
    assert call.reconciliation == (
        "unknown" if missing_baseline else "summary_only"
    )
    if missing_baseline:
        assert "counter_baseline_unknown" in call.gaps
    else:
        assert set(call.gaps) <= {"attribution_missing"}
    assert call.attribution is not None
    assert call.attribution.role == role
    assert call.attribution.session_id == role
    assert call.status == ("nonzero_exit" if failed else "ok")

    records = store.load_usage(call.call_id)
    assert len(records) == 1
    record = records[0]
    assert record["summary"] is True
    event = record["event"]
    assert event["tokens"] == asdict(expected_tokens)
    assert event["provider"] == provider
    assert event["session_id"] == role
    assert event["cli_version"] == adapter_type.cli_version_pin
    assert event["status"] == UsageStatus.MEASURED.value
    assert event["counter_scope"] == (
        CounterScope.CUMULATIVE_SESSION.value
        if missing_baseline else CounterScope.CALL_TOTAL.value
    )
    assert event["source"] == (
        "cli_result" if provider == "claude" else "cli_turn_completed"
    )
    assert call.evidence_refs == (record["evidence_ref"],)

    # Erneutes Lesen aus einem neuen Ledger zaehlt nichts doppelt.
    reopened = CallLedger(RunStore(tmp_path, "b"))
    assert reopened.usage_report() == report
    if missing_baseline:
        with pytest.raises(
            SafetyStop, match="counter_baseline_unknown"
        ):
            reopened.reserve(
                "after-turn", role, True, adapter.name,
                limits=SafetyLimits(),
            )
    else:
        reopened.reserve("after-turn", role, True, adapter.name)


def _stub_measurements(monkeypatch, adapter):
    """Kein Zugriff auf echte Sitzungsdateien oder Kontingente."""
    monkeypatch.setattr(
        adapter,
        "measure_context",
        lambda _session: ContextMeasurement(
            ContextStatus.MEASURED, tokens=0
        ),
    )
    monkeypatch.setattr(
        adapter,
        "measure_quota",
        lambda _session: QuotaMeasurement(
            QuotaStatus.MEASURED,
            used_percent=0.0,
            resets_at=9_999_999_999,
        ),
    )


def _run_claude_call(tmp_path, monkeypatch, events, *, exit_code=0):
    """Lauf, dessen Worker den Strom ``events`` über eine Fake-CLI und
    den echten Adapter liefert; ein ``str`` ist eine rohe Zeile."""
    executable, _ = write_usage_cli(
        tmp_path,
        "claude",
        ClaudeCliAdapter.cli_version_pin,
        "\n".join(
            event if isinstance(event, str) else json.dumps(event)
            for event in events
        ),
        exit_code=exit_code,
    )
    adapter = ClaudeCliAdapter(executable=str(executable))
    _stub_measurements(monkeypatch, adapter)
    agents = {
        "worker": agent_session(
            adapter,
            "worker",
            "model",
            Effort.LOW,
            spec=spec_for(adapter),
        ),
        "review": MockAnswers(LOCAL, [_answer("PASS")]),
    }
    result = _booked_runner(tmp_path, agents).start({})
    return result, CallLedger(RunStore(tmp_path, "b")).totals()


_DONE = json.dumps({"attempt": "b:1", "event": "done"})


def _three_done_rounds():
    return three_rounds(_DONE)


def test_all_rounds_of_a_claude_call_reach_the_totals(
    tmp_path, monkeypatch
):
    rounds = _three_done_rounds()
    result, totals = _run_claude_call(tmp_path, monkeypatch, rounds)
    assert result["status"] == "finished", result.get("reason")
    assert totals["tokens"] == 434129
    assert totals["gaps"] == []

    last = rounds[-1]["model_usage_since_last_result"]["claude-sonnet"]
    last_fresh = sum(
        last[name]
        for name in (
            "inputTokens",
            "outputTokens",
            "cacheCreationInputTokens",
        )
    )
    limit = 400_000
    assert last_fresh == 1097 < limit < totals["tokens"]
    assert limit_reasons(
        {"role": "worker", "tokens": totals["tokens"]},
        {
            "run": {
                "max_agent_calls": 100,
                "max_fresh_tokens": limit,
                "max_claude_cost_usd": 100.0,
            },
            "role": {},
        },
    ) == [
        "Token-Grenze erreicht: 434129 "
        f"(Profil: limits.run.max_fresh_tokens = {limit})"
    ]


def test_a_lost_result_event_is_a_gap_in_the_totals(
    tmp_path, monkeypatch
):
    first, _, last = _three_done_rounds()
    result, totals = _run_claude_call(
        tmp_path, monkeypatch, [first, last]
    )
    assert result["status"] != "finished"
    assert totals["gaps"] != []


@pytest.mark.parametrize("exit_code", [0, 7])
@pytest.mark.parametrize(
    "opening",
    [claude_assistant_event, claude_init_event],
    ids=["assistant", "init-only"],
)
def test_an_open_round_is_a_gap_in_the_totals(
    tmp_path, monkeypatch, opening, exit_code
):
    result, totals = _run_claude_call(
        tmp_path,
        monkeypatch,
        [*_three_done_rounds(), opening()],
        exit_code=exit_code,
    )
    assert result["status"] != "finished"
    assert totals["tokens"] == 434129
    assert totals["gaps"] == [
        "Verbrauchsabgleich unvollstaendig: measurement_incomplete"
    ]


@pytest.mark.parametrize("exit_code", [0, 7])
def test_an_unreadable_last_result_is_a_gap_in_the_totals(
    tmp_path, monkeypatch, exit_code
):
    result, totals = _run_claude_call(
        tmp_path,
        monkeypatch,
        rounds_with_unreadable_last(_DONE),
        exit_code=exit_code,
    )
    assert result["status"] != "finished"
    assert totals["tokens"] == 433032
    assert totals["gaps"] == [
        "Verbrauchsabgleich unvollstaendig: measurement_incomplete"
    ]
