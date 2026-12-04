"""Ergebnisstrom der Claude-CLI zerlegen und Verbrauch lesen."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass

from ki_dev.usage import normalize_claude_cli_result

from .claude_quota import five_hour_window
from .counts import count


@dataclass(frozen=True)
class ClaudeStream:
    """``result_line`` ist die letzte ``result``-Zeile, ``results``
    sind alle lesbaren ``result``-Ereignisse in Stromfolge, ``quota``
    ist der 5h-Kontingentwert."""

    result_line: str
    quota: tuple[float, int] | None
    results: tuple[dict, ...]


def claude_stream(stdout: str) -> ClaudeStream:
    """Zerlegt ``--output-format stream-json --verbose``.

    ``quota`` stammt aus dem letzten ``rate_limit_event``
    (``five_hour_window``); ein ungueltiges letztes Ereignis ergibt
    keinen Wert. Ohne ``result``-Zeile ist ``result_line`` das
    unveraenderte ``stdout``, damit ``claude_result`` den Fehler
    meldet.
    """
    result_line = stdout
    results = []
    last_event = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "result":
            result_line = line
            results.append(event)
        elif event.get("type") == "rate_limit_event":
            last_event = event
    quota = None if last_event is None else five_hour_window(last_event)
    return ClaudeStream(result_line, quota, tuple(results))


def _claude_usage(value: dict) -> dict[str, int | float]:
    source = value.get("usage")
    if not isinstance(source, dict):
        raise ValueError("Claude-usage fehlt")
    usage = {
        key: count(source, key)
        for key in (
            "input_tokens",
            "output_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
        )
    }
    usage["num_turns"] = count(value, "num_turns")
    cost = value.get("total_cost_usd")
    if (
        type(cost) not in (float, int)
        or not math.isfinite(cost)
        or cost < 0
    ):
        raise ValueError("Claude-total_cost_usd fehlt/ungueltig")
    usage["cost_usd"] = cost
    return usage


def _claude_usage_event(
    usage, session_id: str | None, cli_version: str | None
):
    if usage is None:
        return None
    return normalize_claude_cli_result(
        usage, cli_version=cli_version, session_id=session_id
    )
