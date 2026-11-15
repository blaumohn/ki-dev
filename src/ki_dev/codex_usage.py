"""Codex-Sitzungsstände und ihre persistierte Startbasis."""

from dataclasses import replace

from ki_dev.usage import CounterScope, UsageEvent
from ki_dev.usage_evidence import validate_usage_observation


def codex_session_event(
    event: UsageEvent | None, *, resumed: bool, observed_at: float
) -> UsageEvent | None:
    if event is None:
        return None
    return replace(
        event,
        counter_scope=(
            CounterScope.CUMULATIVE_SESSION
            if resumed
            else event.counter_scope
        ),
        event_time=observed_at,
        observed_at=observed_at,
    )


def attach_codex_baseline(record: dict, previous: list[dict]) -> dict:
    """Nur ein belegter Vorstand derselben Sitzung ist eine Basis."""
    event = record["event"]
    if (
        event["provider"] != "codex"
        or event["source"] != "cli_turn_completed"
        or event["counter_scope"] != CounterScope.CUMULATIVE_SESSION
        or record["baseline"] is not None
    ):
        return record
    for old in previous:
        validate_usage_observation(old)
    candidates = [
        old["event"]
        for old in previous
        if old["summary"]
        and old["event"]["provider"] == event["provider"]
        and old["event"]["session_id"] == event["session_id"]
        and old["event"]["event_time"] is not None
        and event["event_time"] is not None
        and old["event"]["event_time"] < event["event_time"]
    ]
    if not candidates:
        return record
    latest_time = max(old["event_time"] for old in candidates)
    latest = [
        old for old in candidates if old["event_time"] == latest_time
    ]
    if (
        latest[0]["source"] != "cli_turn_completed"
        or latest[0]["counter_scope"]
        not in (
            CounterScope.CALL_TOTAL,
            CounterScope.CUMULATIVE_SESSION,
        )
        or any(old != latest[0] for old in latest)
    ):
        return record
    return {
        **record,
        "baseline": {
            **latest[0],
            "counter_scope": CounterScope.CUMULATIVE_SESSION.value,
        },
    }
