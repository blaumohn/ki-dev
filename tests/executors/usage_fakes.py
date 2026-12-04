"""Lokale CLI-Doubles und Claude-Ereignisse fuer Verbrauchstests, ohne
Modellzugriff."""

from __future__ import annotations

import sys
from pathlib import Path


def write_usage_cli(
    directory: Path,
    provider: str,
    version: str,
    output: str,
    *,
    exit_code: int = 0,
) -> tuple[Path, Path]:
    """CLI mit realistischer Versionsantwort und festem Turnergebnis.

    Die Aufrufspur enthaelt nur 'version'/'turn', keine Argumente,
    Prompts oder Antworten. Das Schreiben startet keinen Prozess.
    """
    version_output = (
        f"codex-cli {version}"
        if provider == "codex"
        else f"{version} (Claude Code)"
    )
    executable = directory / f"fake-{provider}"
    trace = directory / f"{provider}-calls.txt"
    executable.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "is_version = sys.argv[1:] == ['--version']\n"
        f"with open({str(trace)!r}, 'a') as trace:\n"
        "    trace.write('version\\n' if is_version else 'turn\\n')\n"
        "if is_version:\n"
        f"    print({version_output!r})\n"
        "else:\n"
        "    sys.stdin.read()\n"
        f"    print({output!r})\n"
        f"    sys.exit({exit_code})\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    return executable, trace


# Zähler in ``usage``: Name in ``model_usage_since_last_result`` und
# Standardwert.
_COUNTERS = {
    "input_tokens": ("inputTokens", 10),
    "output_tokens": ("outputTokens", 20),
    "cache_read_input_tokens": ("cacheReadInputTokens", 500),
    "cache_creation_input_tokens": ("cacheCreationInputTokens", 30),
}


def claude_result_event(index: int = 0, **overrides) -> dict:
    """``result``-Ereignis der Claude-CLI; ``index`` ist seine Stelle
    im Strom (``result_index``). ``overrides`` ersetzt jedes Feld. Ohne
    ausdrückliche Übergabe folgt ``model_usage_since_last_result`` aus
    dem endgültigen ``usage``."""
    event = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "fertig",
        "num_turns": 3,
        "total_cost_usd": 0.2,
        "usage": {key: value for key, (_, value) in _COUNTERS.items()},
        "permission_denials": [],
        "result_index": index,
        **overrides,
    }
    if "model_usage_since_last_result" not in event:
        event["model_usage_since_last_result"] = _model_usage(
            event["usage"]
        )
    return event


def _model_usage(usage: object) -> dict:
    """Zähler eines Modells passend zu ``usage``. Ein ungültiges
    ``usage`` ergibt die Standardzähler, damit nur ``usage`` ungültig
    ist."""
    valid = isinstance(usage, dict) and all(
        type(usage.get(key)) is int and usage[key] >= 0
        for key in _COUNTERS
    )
    counters = {
        name: usage[key] if valid else default
        for key, (name, default) in _COUNTERS.items()
    }
    return {"claude-test": counters}


def claude_rate_limit_event(
    utilization: float = 0.14, resets_at: int = 9_999_999_999
) -> dict:
    """``rate_limit_event`` mit 5h- und 7-Tage-Fenster; die Parameter
    gelten für das 5h-Fenster."""
    return {
        "type": "rate_limit_event",
        "rate_limit_info": {
            "rateLimitType": "five_hour",
            "unifiedWindows": {
                "five_hour": {
                    "utilization": utilization,
                    "resetsAt": resets_at,
                },
                "seven_day": {"utilization": 0.59, "resetsAt": 1},
            },
        },
    }
