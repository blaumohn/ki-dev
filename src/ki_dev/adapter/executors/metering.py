"""Strukturierte CLI-Ergebnisse fuer begrenzte Agentenaufrufe."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from ki_dev.usage import normalize_codex_turn_usage

from .claude_denials import denied_tools
from .claude_quota import account_limit
from .claude_sessions import find_claude_sessions
from .claude_usage import (
    ClaudeStream,
    _claude_usage,
    _claude_usage_event,
    partial_note,
)
from .contract import TurnResult, TurnStatus
from .counts import count


def claude_result(
    result: TurnResult,
    stream: ClaudeStream,
    *,
    session_id: str | None = None,
    cli_version: str | None = None,
    raw_sessions_read: tuple[str, ...] = (),
) -> TurnResult:
    """Budgetabbrueche trotz Exitcode 0 erkennen. Verweigerte
    Werkzeuge entwerten keine gueltige Antwort; sie stehen als Hinweis
    in ``denied_tools``. Ein ungueltiges ``permission_denials`` ist ein
    Abbruch, nie ein fehlender Verbrauchsnachweis. Ein Limitfehler im
    Text ``result`` eines Abbruchs setzt ``quota_exhausted`` (mit
    ``stream.quota``, dem 5h-Wert des Turns, fuer die Zuruecksetzung).
    ``stream`` muss aus ``result.stdout`` stammen; Antwort und Status
    kommen aus seiner ``result``-Zeile, der Verbrauch aus allen
    ``result``-Ereignissen. Eine offene Runde (``stream.open_round``)
    ist immer ein Abbruch; der Verbrauch der fertigen Runden bleibt als
    Teilwert erhalten. ``raw_sessions_read`` (aus
    :func:`raw_session_reads`) steht als Hinweis in jedem Ergebnis,
    auch ohne lesbare ``result``-Zeile."""
    result = replace(
        result,
        stdout=stream.result_line,
        raw_sessions_read=raw_sessions_read,
    )
    if not result.stdout.strip():
        return missing_result(result)
    try:
        value = json.loads(result.stdout)
        if not isinstance(value, dict) or value.get("type") != "result":
            raise ValueError("Claude-result fehlt")
        text = value.get("result", "")
        if not isinstance(text, str):
            raise ValueError("Claude-result ist kein Text")
        try:
            denied, invalid = denied_tools(value), None
        except ValueError as exc:
            denied, invalid = (), str(exc)
        failed = (
            not result.ok
            or value.get("is_error") is not False
            or value.get("subtype") != "success"
            or invalid is not None
        )
        if failed or stream.open_round:
            usage, note = _failed_usage(stream, failed)
            detail = _claude_failure(value, text, denied, invalid)
            exhausted, resets = account_limit(text, stream.quota)
            return replace(
                result,
                status=TurnStatus.NONZERO_EXIT,
                stdout=text,
                usage=usage,
                usage_event=_claude_usage_event(
                    usage, session_id, cli_version, note
                ),
                error="; ".join(filter(None, (detail[:2000], note))),
                denied_tools=denied,
                quota_exhausted=exhausted,
                quota_resets=resets,
            )
        usage = _claude_usage(stream.results)
        return replace(
            result,
            stdout=_claude_answer(value, text),
            usage=usage,
            usage_event=_claude_usage_event(
                usage, session_id, cli_version
            ),
            denied_tools=denied,
        )
    except (ValueError, TypeError) as exc:
        return missing_result(result, str(exc))


def _failed_usage(
    stream: ClaudeStream, failed: bool
) -> tuple[dict[str, int | float] | None, str | None]:
    """Verbrauch eines Abbruchs und, bei offener Runde, der Hinweis zum
    Teilwert. ``failed``: Der Aufruf ist auch ohne offene Runde ein
    Fehlschlag; dann ergeben ungültige Ereignisse unbekannten Verbrauch.
    Sonst geht ihr ``ValueError``/``TypeError`` an den Aufrufer, der den
    fehlenden Nachweis meldet."""
    try:
        usage = _claude_usage(stream.results)
    except (ValueError, TypeError):
        if not failed:
            raise
        return None, None
    return usage, partial_note(stream)


def _claude_failure(
    value: dict, text: str, denied: tuple[str, ...], invalid: str | None
) -> str:
    """Grund eines Abbruchs zum Lesen: die Meldung der CLI zuerst, sie
    steht auch im gekürzten Verlauf."""
    parts = [text] if text else []
    if value.get("subtype") != "success":
        parts.append(f"subtype={value.get('subtype')}")
    if value.get("errors"):
        errors = json.dumps(value["errors"], ensure_ascii=False)
        parts.append(f"errors={errors}")
    if invalid:
        parts.append(invalid)
    elif denied:
        parts.append("Berechtigung verweigert: " + ", ".join(denied))
    return "; ".join(parts) or "Claude meldet Fehler ohne Text"


def _claude_answer(value: dict, text: str) -> str:
    """Mit ``--json-schema`` steht die Antwort als Objekt in
    ``structured_output``; ``result`` ist dort nur Text des Modells."""
    structured = value.get("structured_output")
    if structured is None:
        return text
    return json.dumps(structured, ensure_ascii=False)


def codex_result(
    result: TurnResult,
    *,
    session_id: str | None = None,
    cli_version: str | None = None,
) -> TurnResult:
    """JSONL trennt Agentenantwort, Verbrauch und Turn-Fehler."""
    try:
        events = [
            json.loads(line) for line in result.stdout.splitlines()
        ]
        if any(not isinstance(event, dict) for event in events):
            raise ValueError("Codex-Ereignis ist kein Objekt")
        completed = [
            e for e in events if e.get("type") == "turn.completed"
        ]
        failures = [
            e
            for e in events
            if e.get("type") in ("error", "turn.failed")
        ]
        if failures or not result.ok:
            return _codex_failure_result(
                result, completed, failures, session_id, cli_version
            )
        if len(completed) != 1:
            raise ValueError(
                "genau ein Codex-turn.completed erforderlich"
            )
        source = completed[0]["usage"]
        if not isinstance(source, dict):
            raise ValueError("Codex-usage ist kein Objekt")
        usage = _codex_usage_from_source(source)
        messages = []
        for event in events:
            if event.get("type") == "item.completed":
                item = event.get("item", {})
                if not isinstance(item, dict):
                    raise ValueError("Codex-item ist kein Objekt")
                if item.get("type") == "agent_message":
                    text = item.get("text")
                    if not isinstance(text, str):
                        raise ValueError(
                            "Codex-Agentenantwort ist kein Text"
                        )
                    messages.append(text)
        if not messages:
            raise ValueError("Codex-Agentenantwort fehlt")
        return replace(
            result,
            stdout=messages[-1],
            usage=usage,
            usage_event=_codex_usage_event(
                source, session_id, cli_version
            ),
        )
    except (ValueError, TypeError, KeyError) as exc:
        return missing_result(result, str(exc))


def _codex_usage_from_source(source: dict) -> dict[str, int]:
    input_tokens = count(source, "input_tokens")
    cached = count(source, "cached_input_tokens")
    if cached > input_tokens:
        raise ValueError("Cache-Tokens groesser als Input")
    return {
        "input_tokens": input_tokens - cached,
        "cache_read_input_tokens": cached,
        "cache_creation_input_tokens": 0,
        "output_tokens": count(source, "output_tokens"),
    }


def _codex_failure_result(
    result: TurnResult,
    completed: list[dict],
    failures: list[dict],
    session_id: str | None,
    cli_version: str | None,
) -> TurnResult:
    """Ein fehlgeschlagener Aufruf verwirft keinen bereits vorhandenen,
    gueltigen ``turn.completed``-Summenbeleg (R1, ki-dev-ablauf-wu0.3).
    Fehlt der Beleg oder ist er ungueltig, bleibt ``usage``/
    ``usage_event`` ``None`` statt eines erfundenen Nullverbrauchs.

    ``status`` bleibt der urspruengliche Nicht-Erfolgsstatus (z. B.
    ``TIMEOUT``/``START_ERROR`` eines real abgebrochenen Prozesses)
    und wird nur bei ``OK`` auf ``NONZERO_EXIT`` herabgestuft (Exitcode
    0, aber inhaltlicher Fehler/`failures` in der JSONL) -- sonst
    wuerde ein Timeout stillschweigend als Nicht-Null-Exit erscheinen,
    entgegen der eigenen ``TurnStatus``-Vertragsaussage ("bewusst
    disjunkt", siehe ``contract.py``; Review-Nachtrag 2026-09-18
    12:50, ki-dev-ablauf-wu0.3)."""
    status = (
        TurnStatus.NONZERO_EXIT
        if result.status is TurnStatus.OK
        else result.status
    )
    usage = None
    usage_event = None
    usage_note = None
    if len(completed) == 1:
        source = completed[0].get("usage")
        if isinstance(source, dict):
            try:
                usage = _codex_usage_from_source(source)
            except ValueError as exc:
                usage_note = f"; turn.completed-usage ungueltig: {exc}"
            else:
                usage_event = _codex_usage_event(
                    source, session_id, cli_version
                )
    error = (
        json.dumps(failures, ensure_ascii=False)
        if failures
        else result.error or result.stderr
    )[:2000]
    return replace(
        result,
        status=status,
        usage=usage,
        usage_event=usage_event,
        error=error + (usage_note or ""),
    )


def _codex_usage_event(
    source, session_id: str | None, cli_version: str | None
):
    # Bewusst die rohe, noch nicht um Cache bereinigte Quelle -- der
    # Messvertrag erwartet Codex' Rohfeldschema (``input_tokens``
    # inkl. Cache), nicht das hiesige, bereits umgerechnete
    # ``usage``-Schema.
    return normalize_codex_turn_usage(
        source, cli_version=cli_version, session_id=session_id
    )


def claude_context_tokens(session_id: str, root: Path) -> int:
    """Letzten realen Request ohne synthetische Nullusage lesen."""
    paths = find_claude_sessions(root, session_id)
    if len(paths) != 1:
        raise ValueError(
            "Claude-Sitzungsverbrauch fehlt oder ist mehrdeutig"
        )
    latest = None
    with paths[0].open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(
                    "Claude-Sitzungseintrag ist kein Objekt"
                )
            message = row.get("message", {})
            if not isinstance(message, dict):
                raise ValueError(
                    "Claude-Sitzungsnachricht ist kein Objekt"
                )
            if (
                row.get("type") == "assistant"
                and message.get("model") != "<synthetic>"
                and message.get("usage") is not None
            ):
                source = message["usage"]
                if not isinstance(source, dict):
                    raise ValueError(
                        "Claude-Sitzungsverbrauch ungueltig"
                    )
                latest = sum(
                    count(source, key)
                    for key in (
                        "input_tokens",
                        "cache_read_input_tokens",
                        "cache_creation_input_tokens",
                    )
                )
    if latest is None:
        raise ValueError("Claude-Sitzung hat keinen Verbrauchsnachweis")
    return latest


def missing_result(result: TurnResult, detail: str = "") -> TurnResult:
    if not result.ok:
        return replace(
            result,
            error="; ".join(
                filter(
                    None,
                    (
                        result.error,
                        result.stderr[:2000],
                        result.stdout[:2000],
                        detail,
                    ),
                )
            ),
        )
    return replace(
        result,
        status=TurnStatus.NONZERO_EXIT,
        error=f"Verbrauchsnachweis fehlt/ungueltig: {detail}",
    )
