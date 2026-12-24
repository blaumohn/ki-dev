"""Ergebnisstrom der Claude-CLI zerlegen und Verbrauch lesen."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass

from jsonschema import Draft202012Validator

from ki_dev.usage import normalize_claude_cli_result

from .claude_quota import five_hour_window

# Schlüssel in ``TurnResult.usage`` und in
# ``model_usage_since_last_result`` je Modell.
_TOKEN_COUNTERS = {
    "input_tokens": "inputTokens",
    "output_tokens": "outputTokens",
    "cache_read_input_tokens": "cacheReadInputTokens",
    "cache_creation_input_tokens": "cacheCreationInputTokens",
}
_COUNT_SCHEMA = {"type": "integer", "minimum": 0}
# Weitere Felder, auch je Modell, sind erlaubt.
_RESULT_VALIDATOR = Draft202012Validator(
    {
        "type": "object",
        "required": [
            "model_usage_since_last_result",
            "num_turns",
            "total_cost_usd",
            "result_index",
        ],
        "properties": {
            "model_usage_since_last_result": {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "required": list(_TOKEN_COUNTERS.values()),
                    "properties": dict.fromkeys(
                        _TOKEN_COUNTERS.values(), _COUNT_SCHEMA
                    ),
                },
            },
            "num_turns": _COUNT_SCHEMA,
            "total_cost_usd": {"type": "number", "minimum": 0},
            "result_index": _COUNT_SCHEMA,
        },
    }
)


@dataclass(frozen=True)
class ClaudeStream:
    """``result_line`` ist die letzte ``result``-Zeile, ``results``
    sind alle lesbaren ``result``-Ereignisse in Stromfolge, ``quota``
    ist der 5h-Kontingentwert. War eine ``result``-Zeile unlesbar,
    fehlt ihr Ereignis in ``results``; die Nummernprüfung des
    Verbrauchs deckt die Lücke auf, sofern danach noch eines folgt.
    War die letzte ``result``-Zeile unlesbar, greift ``open_round``
    über die ``system/init``- und ``assistant``-Ereignisse ihrer Runde;
    ist die einzige ``result``-Zeile unlesbar, gilt der Strom als ohne
    ``result``-Ereignis.
    ``open_round``: Nach dem letzten lesbaren ``result``-Ereignis
    begann eine weitere Runde, die ohne eigenes ``result`` endete.
    ``tool_uses`` sind die ``tool_use``-Blöcke der ``assistant``-
    Ereignisse als ``(Werkzeug, Eingabe)`` in Stromfolge."""

    result_line: str
    quota: tuple[float, int] | None
    results: tuple[dict, ...]
    open_round: bool
    tool_uses: tuple[tuple[str, dict], ...] = ()


def claude_stream(stdout: str) -> ClaudeStream:
    """Zerlegt ``--output-format stream-json --verbose``.

    ``quota`` stammt aus dem letzten ``rate_limit_event``
    (``five_hour_window``); ein ungueltiges letztes Ereignis ergibt
    keinen Wert. Ohne ``result``-Zeile ist ``result_line`` das
    unveraenderte ``stdout``, damit ``claude_result`` den Fehler
    meldet. ``open_round`` gilt, wenn nach einem ``result``-Ereignis
    ein ``assistant``-Ereignis oder ``system`` mit ``subtype`` ``init``
    folgt; andere Ereignisse öffnen keine Runde.
    """
    result_line = stdout
    results = []
    last_event = None
    open_round = False
    tool_uses = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        tool_uses.extend(_tool_uses(event))
        if event.get("type") == "result":
            result_line = line
            results.append(event)
            open_round = False
        elif event.get("type") == "rate_limit_event":
            last_event = event
        elif results and _starts_round(event):
            open_round = True
    quota = None if last_event is None else five_hour_window(last_event)
    return ClaudeStream(
        result_line, quota, tuple(results), open_round, tuple(tool_uses)
    )


def _tool_uses(event: dict) -> list[tuple[str, dict]]:
    """Werkzeugaufrufe eines ``assistant``-Ereignisses. Einen Block
    ohne Namen oder ohne Eingabe als Objekt führt die CLI nicht aus;
    er nennt kein Lesen und fehlt deshalb."""
    if event.get("type") != "assistant":
        return []
    message = event.get("message")
    content = (
        message.get("content") if isinstance(message, dict) else None
    )
    if not isinstance(content, list):
        return []
    return [
        (block["name"], block["input"])
        for block in content
        if isinstance(block, dict)
        and block.get("type") == "tool_use"
        and isinstance(block.get("name"), str)
        and isinstance(block.get("input"), dict)
    ]


def _starts_round(event: dict) -> bool:
    """``system/init`` steht am Anfang jeder Runde vor der ersten
    Modellanfrage."""
    if event.get("type") == "assistant":
        return True
    return (
        event.get("type") == "system" and event.get("subtype") == "init"
    )


def partial_note(stream: ClaudeStream) -> str | None:
    """Hinweis zum Teilverbrauch bei offener Runde, sonst ``None``.
    Seine Rundenzahl zählt nur lesbare ``result``-Ereignisse."""
    if not stream.open_round:
        return None
    return (
        "Verbrauch nur teilweise bekannt: Abbruch nach "
        f"{len(stream.results)} fertigen Runden"
    )


def _claude_usage(results: tuple[dict, ...]) -> dict[str, int | float]:
    """Verbrauch eines Aufrufs: Tokens und ``num_turns`` sind die
    Summe über alle ``result``-Ereignisse (je Runde der CLI eines) und
    Modelle, ``cost_usd`` ist die laufende Summe des letzten.
    ``ValueError`` mit Feldpfad, sobald ein Ereignis ungültig ist oder
    die ``result_index``-Nummern nicht lückenlos ab 0 zählen."""
    if not results:
        raise ValueError("results fehlt")
    for index, event in enumerate(results):
        _check_result_event(event, f"results[{index}]")
    _check_result_order(results)
    usage = {
        key: sum(
            model[name]
            for event in results
            for model in event["model_usage_since_last_result"].values()
        )
        for key, name in _TOKEN_COUNTERS.items()
    }
    usage["num_turns"] = sum(event["num_turns"] for event in results)
    usage["cost_usd"] = results[-1]["total_cost_usd"]
    return usage


def _check_result_event(event: dict, path: str) -> None:
    """Meldet den ersten Verstoß eines Ereignisses, ohne dessen Wert."""
    errors = sorted(
        _RESULT_VALIDATOR.iter_errors(event),
        key=lambda error: error.json_path,
    )
    if errors:
        field = list(errors[0].absolute_path)
        if errors[0].validator == "required":
            field.append(
                next(
                    name
                    for name in errors[0].validator_value
                    if name not in errors[0].instance
                )
            )
        raise ValueError(
            ".".join([path, *map(str, field)]) + " fehlt/ungueltig"
        )
    _check_numbers(event, path)


def _check_numbers(event: dict, path: str) -> None:
    """Was das Schema durchlässt: ``1.0`` gilt dort als Ganzzahl,
    ``NaN`` und Unendlich als Zahl ab 0."""
    models = event["model_usage_since_last_result"]
    for model, counters in models.items():
        for name in _TOKEN_COUNTERS.values():
            if type(counters[name]) is not int:
                raise ValueError(
                    f"{path}.model_usage_since_last_result."
                    f"{model}.{name} fehlt/ungueltig"
                )
    for name in ("num_turns", "result_index"):
        if type(event[name]) is not int:
            raise ValueError(f"{path}.{name} fehlt/ungueltig")
    if not math.isfinite(event["total_cost_usd"]):
        raise ValueError(f"{path}.total_cost_usd fehlt/ungueltig")


def _check_result_order(results: tuple[dict, ...]) -> None:
    """Die CLI zählt ``result_index`` je Prozess ab 0; eine Abweichung
    zeigt ein verlorenes oder doppeltes Ereignis."""
    for index, event in enumerate(results):
        if event["result_index"] != index:
            raise ValueError(
                f"results[{index}].result_index fehlt/ungueltig"
            )


def _claude_usage_event(
    usage,
    session_id: str | None,
    cli_version: str | None,
    incomplete: str | None = None,
):
    if usage is None:
        return None
    return normalize_claude_cli_result(
        usage,
        cli_version=cli_version,
        session_id=session_id,
        incomplete=incomplete,
    )
