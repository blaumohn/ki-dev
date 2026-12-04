"""Normalisierung der CLI-Turnergebnisse von Claude und Codex
(ki-dev-ablauf-wu0.2).

Normalisiert Rohverbrauchsdaten aus den CLI-Turnergebnissen von Claude
und Codex auf den gemeinsamen, versionierten Messvertrag
(``ki_dev.usage_model``). Reine deterministische
Normalisierung: kein Modellaufruf, keine Freigabeentscheidung, keine
Zurechnung zu Auftrag/Lauf (siehe ``runner.call_ledger.CallLedger``,
ki-dev-ablauf-wu0.3).

Providersemantik ist nicht identisch: Codex liefert ``input_tokens``
inklusive Cache (siehe normalize_codex_turn_usage), Claude liefert
``input_tokens``, ``cache_read_input_tokens`` und
``cache_creation_input_tokens`` als drei getrennte Felder.
Reasoning/Thinking ist bei beiden Anbietern bereits in
``output_tokens`` enthalten, kein zusaetzlicher Summand (empirisch an
echten lokalen Messdaten geprueft: Codex
``reasoning_output_tokens <= output_tokens`` und
``total_tokens == input_tokens + output_tokens``; Claude
``output_tokens_details.thinking_tokens <= output_tokens`` und
``cache_creation.ephemeral_5m_input_tokens +
_1h_input_tokens == cache_creation_input_tokens``).
Diese Pruefung erfolgte ausschliesslich ueber Feldnamen/Zaehler, nie
ueber Rohinhalte (siehe .ki-dev/leitlinien/arbeitsregeln.de.yaml,
Abschnitt verbrauchsmessung).
"""

from __future__ import annotations

from ki_dev.usage_model import (
    CounterScope,
    TokenCounts,
    UsageEvent,
    UsageStatus,
    measured_or_partial,
    nonneg_int,
    unavailable,
)

__all__ = [
    "CounterScope",
    "TokenCounts",
    "UsageEvent",
    "UsageStatus",
    "normalize_claude_cli_result",
    "normalize_codex_turn_usage",
]


# --- Claude: CLI-Turnergebnis (``claude -p``, Summe über alle
# "result"-Ereignisse; flache Felder, siehe
# executors/claude_usage.py:_claude_usage). ---


def normalize_claude_cli_result(
    usage: object,
    *,
    cli_version: str | None = None,
    requested_model: str | None = None,
    session_id: str | None = None,
    observed_at: float | None = None,
    incomplete: str | None = None,
) -> UsageEvent:
    """``incomplete`` nennt, warum ``usage`` nur einen Teil des Aufrufs
    erfasst; gültige Zähler sind dann ``PARTIAL``."""
    # Ein CLI-Aufruf kann intern mehrere Runden und Modell-Requests
    # umfassen; ``usage`` ist die Summe über alle "result"-Ereignisse,
    # kein Einzel-Request (siehe CounterScope-Docstring).
    scope = CounterScope.CALL_TOTAL
    if not isinstance(usage, dict):
        return unavailable(
            "claude",
            "cli_result",
            scope,
            "usage fehlt oder ist kein Objekt",
            cli_version=cli_version,
            requested_model=requested_model,
            session_id=session_id,
            observed_at=observed_at,
        )
    fields = {
        key: nonneg_int(usage.get(key))
        for key in (
            "input_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
            "output_tokens",
        )
    }
    if any(value is None for value in fields.values()):
        return unavailable(
            "claude",
            "cli_result",
            scope,
            "Tokenzaehler fehlt oder ist ungueltig",
            cli_version=cli_version,
            requested_model=requested_model,
            session_id=session_id,
            observed_at=observed_at,
        )
    tokens = TokenCounts(
        fresh_input=fields["input_tokens"],
        cache_read=fields["cache_read_input_tokens"],
        cache_creation=fields["cache_creation_input_tokens"],
        output=fields["output_tokens"],
    )
    status, note = measured_or_partial(
        "claude", cli_version, "cli_version"
    )
    if incomplete is not None:
        status = UsageStatus.PARTIAL
        note = "; ".join(filter(None, (incomplete, note)))
    return UsageEvent(
        status,
        "claude",
        "cli_result",
        scope,
        cli_version=cli_version,
        requested_model=requested_model,
        session_id=session_id,
        observed_at=observed_at,
        tokens=tokens,
        detail=note,
    )

# --- Codex: CLI-Turnergebnis (``codex exec --json``,
# ``turn.completed``-Ereignis, siehe
# executors/metering.py:codex_result). ---


def normalize_codex_turn_usage(
    usage: object,
    *,
    cli_version: str | None = None,
    requested_model: str | None = None,
    session_id: str | None = None,
    observed_at: float | None = None,
) -> UsageEvent:
    # Ein CLI-Turn kann intern mehrere Modell-Requests umfassen (z. B.
    # Werkzeugnutzung); ``turn.completed`` ist deren Gesamtsumme, kein
    # Einzel-Request (siehe CounterScope-Docstring).
    scope = CounterScope.CALL_TOTAL
    if not isinstance(usage, dict):
        return unavailable(
            "codex",
            "cli_turn_completed",
            scope,
            "usage fehlt oder ist kein Objekt",
            cli_version=cli_version,
            requested_model=requested_model,
            session_id=session_id,
            observed_at=observed_at,
        )
    input_total = nonneg_int(usage.get("input_tokens"))
    cached = nonneg_int(usage.get("cached_input_tokens"))
    output = nonneg_int(usage.get("output_tokens"))
    if (
        input_total is None
        or cached is None
        or output is None
        or cached > input_total
    ):
        return unavailable(
            "codex",
            "cli_turn_completed",
            scope,
            "Tokenzaehler fehlt, ist ungueltig oder Cache > Input",
            cli_version=cli_version,
            requested_model=requested_model,
            session_id=session_id,
            observed_at=observed_at,
        )
    tokens = TokenCounts(
        fresh_input=input_total - cached,
        cache_read=cached,
        cache_creation=0,
        output=output,
    )
    status, note = measured_or_partial(
        "codex", cli_version, "cli_version"
    )
    return UsageEvent(
        status,
        "codex",
        "cli_turn_completed",
        scope,
        cli_version=cli_version,
        requested_model=requested_model,
        session_id=session_id,
        observed_at=observed_at,
        tokens=tokens,
        detail=note,
    )
