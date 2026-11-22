"""Verbrauchsbelege speichern und zu Berichten zusammenführen."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ki_dev.codex_usage import attach_codex_baseline
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.safety import SafetyStop, validate_usage
from ki_dev.usage import CounterScope, UsageEvent
from ki_dev.usage_accounting import (
    CallUsage,
    UsageAttribution,
    UsagePurpose,
    UsageReport,
    observation,
    reconcile_call,
)
from ki_dev.usage_evidence import validate_usage_observation

type _CallCost = Callable[
    [CallUsage, dict | None, dict | None, list[dict], dict[str, float]],
    CallUsage,
]


def record_usage(
    store: RunStore,
    call_id: str,
    event: UsageEvent,
    evidence_ref: str,
    *,
    summary: bool = False,
    baseline: UsageEvent | None = None,
) -> None:
    if (
        event.counter_scope == CounterScope.CUMULATIVE_SESSION
        and not summary
    ):
        raise ValueError(
            "cumulative counters must be call summaries"
        )
    value = observation(
        event, evidence_ref, summary=summary, baseline=baseline
    )
    with store.usage_lock():
        if (
            not call_id
            or Path(call_id).name != call_id
            or call_id in {".", ".."}
        ):
            raise RunStoreError("ungueltiger Aufrufbezug")
        store._load_json(
            store.run_dir / "calls" / f"{call_id}-start.json"
        )
        # Request identity belongs to exactly one call, even
        # across runs. Paths and observation times are
        # provenance, not identity.
        previous = []
        for path in store.root.glob("*/usage/*/*.json"):
            same_call = (
                path.parent.name == call_id
                and path.parents[2] == store.run_dir
            )
            if same_call:
                continue
            old = store._load_json(path)
            validate_usage_observation(old)
            other = old["event"]
            if (event.provider, event.session_id) != (
                other["provider"],
                other["session_id"],
            ):
                continue
            previous.append(old)
            if evidence_ref == old["evidence_ref"]:
                raise SafetyStop(
                    "Verbrauchsbeleg bereits einem anderen "
                    "Aufruf zugeordnet"
                )
            if (
                not summary
                and not old["summary"]
                and event.request_id
                and event.request_id == other["request_id"]
            ):
                raise SafetyStop(
                    "Request bereits einem anderen Aufruf "
                    "zugeordnet"
                )
            if (
                baseline
                and old["baseline"]
                and event.event_time is not None
                and baseline.event_time is not None
                and other["event_time"] is not None
                and old["baseline"]["event_time"] is not None
                and max(
                    baseline.event_time,
                    old["baseline"]["event_time"],
                )
                < min(event.event_time, other["event_time"])
            ):
                raise SafetyStop(
                    "Ueberlappende kumulative Aufrufintervalle"
                )
        value = attach_codex_baseline(value, previous)
        store.write_usage(call_id, value)


def usage_report(
    store: RunStore,
    cost_for_call: _CallCost,
    *,
    family_id: str | None = None,
    family_revision: str | None = None,
) -> UsageReport:
    with store.usage_lock():
        if family_id is None:
            return load_report(store, cost_for_call)
        calls = []
        for path in sorted(store.root.glob("*/calls")):
            other_store = RunStore(
                store.root, path.parent.name
            )
            report = load_report(other_store, cost_for_call)
            calls.extend(
                call
                for call in report.calls
                if call.attribution
                and call.attribution.family_id == family_id
                and (
                    family_revision is None
                    or call.attribution.family_revision
                    == family_revision
                )
            )
        return UsageReport(tuple(calls))


def load_report(
    store: RunStore, cost_for_call: _CallCost
) -> UsageReport:
    calls_dir = store.run_dir / "calls"
    start_ids = {
        path.name.removesuffix("-start.json")
        for path in calls_dir.glob("*-start.json")
    }
    # Ergebnisnachweise ohne Startdatei (z. B. Altdaten aus vor der
    # Reservierungspflicht) bleiben sichtbar statt stillschweigend
    # ausgelassen zu werden (reconcile_call markiert sie als
    # start_missing statt sie als gemessen auszugeben).
    result_ids = {
        path.name.removesuffix("-result.json")
        for path in calls_dir.glob("*-result.json")
    }
    calls = []
    session_costs: dict[str, float] = {}
    for call_id in sorted(start_ids | result_ids):
        start_path = calls_dir / f"{call_id}-start.json"
        start = (
            store._load_json(start_path)
            if start_path.exists()
            else None
        )
        result_path = calls_dir / f"{call_id}-result.json"
        result = (
            store._load_json(result_path)
            if result_path.exists()
            else None
        )
        result = _without_invalid_usage(result)
        binding = start.get("attribution") if start else None
        attribution = (
            UsageAttribution(
                **{
                    **binding,
                    "purpose": UsagePurpose(binding["purpose"]),
                }
            )
            if binding
            else None
        )
        records = store.load_usage(call_id)
        call = reconcile_call(
            store.run_id, call_id, start, result, records,
            attribution,
        )
        call = cost_for_call(
            call, start, result, records, session_costs
        )
        calls.append(call)
    return UsageReport(tuple(calls))


def is_claude(store: RunStore, call_id: str) -> bool:
    path = store.run_dir / "calls" / f"{call_id}-start.json"
    return (
        path.exists()
        and store._load_json(path).get("provider")
        == "claude-cli"
    )


def _without_invalid_usage(result: dict | None) -> dict | None:
    """Ein gespeicherter ungültiger Beleg zählt nicht als Verbrauch: Der
    Bericht führt den Aufruf als unbekannt
    (``external_effect_unknown``), damit Haltnotiz und Status auch dann
    noch laufen; ``totals`` nennt den Grund als Lücke."""
    if not result or result.get("usage") is None:
        return result
    try:
        validate_usage(result["usage"])
    except SafetyStop:
        return {**result, "usage": None}
    return result
