"""Provider-uebergreifender Tokenmessvertrag (ki-dev-ablauf-wu0.2).

Normalisiert Rohverbrauchsdaten aus den CLI-Turnergebnissen von Claude
und Codex auf eine gemeinsame, versionierte Form. Reine deterministische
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

from dataclasses import dataclass
from enum import StrEnum

from ki_dev.tool_versions import load_tool_versions


class UsageStatus(StrEnum):
    """Vollstaendigkeit einer Tokenmessung, disjunkt von den Werten
    selbst (analog ``ContextStatus``/``QuotaStatus`` in
    ``executors/contract.py``, aber vierwertig: eine Quelle kann intern
    widerspruechlich und damit nur teilweise vertrauenswuerdig sein).

    ``MEASURED``: alle Kategorien vorhanden und mit einer vom Anbieter
    gemeldeten Gesamtsumme konsistent (soweit eine solche existiert).
    ``PARTIAL``: Kategorien vorhanden, aber intern widerspruechlich
    (z. B. gemeldete Gesamtsumme passt nicht zu den Einzelwerten) oder
    unvollstaendig -- die Zahlen werden mitgeliefert, aber als nicht
    voll vertrauenswuerdig gekennzeichnet, nicht stillschweigend als
    ``0`` verworfen.
    ``UNAVAILABLE``: keine nutzbaren Tokenwerte in dieser Quelle.
    ``UNSUPPORTED``: dieser Quellentyp liefert grundsaetzlich keine
    Tokenmessung (analog ``ContextStatus.UNSUPPORTED``).
    """

    MEASURED = "measured"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED = "unsupported"


class CounterScope(StrEnum):
    """Ob ein Tokenwert genau einen Modell-Request, eine ganze CLI-
    Turnantwort (moeglicherweise mehrere interne Requests, z. B. durch
    Werkzeugnutzung) oder eine kumulierte Sitzungssumme beschreibt.
    Messvertrag: "Kontextbelegung eines Requests, kumulierte
    Eingabetokens ueber viele Requests und Kontingentprozent sind
    unterschiedliche Messgroessen"; "CLI-Gesamtsummen und darin
    enthaltene Einzelrequests dienen dem Abgleich, nicht einer
    doppelten Buchung". Kontingent bleibt ``QuotaMeasurement`` in
    ``executors/contract.py``."""

    PER_REQUEST = "per_request"
    CALL_TOTAL = "call_total"
    CUMULATIVE_SESSION = "cumulative_session"


@dataclass(frozen=True)
class TokenCounts:
    """Normalisierte Tokenkategorien; jede Tokenmenge genau einmal
    enthalten. ``fresh_input`` ist Input ohne Cache-Anteil (bei Codex
    bereits um den Cache-Anteil bereinigt, siehe Moduldoc).
    ``reasoning_output`` und die ephemeren Cache-Unterkategorien sind
    informative, bereits in ``output`` bzw. ``cache_creation``
    enthaltene Unterkategorien -- nicht zusaetzlich zu ``total``
    addieren."""

    fresh_input: int
    cache_read: int
    cache_creation: int
    output: int
    reasoning_output: int | None = None
    cache_creation_ephemeral_5m: int | None = None
    cache_creation_ephemeral_1h: int | None = None

    def __post_init__(self) -> None:
        for name in (
            "fresh_input",
            "cache_read",
            "cache_creation",
            "output",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"TokenCounts.{name} muss eine nicht negative "
                    "Ganzzahl sein"
                )
        if self.reasoning_output is not None:
            if (
                type(self.reasoning_output) is not int
                or self.reasoning_output < 0
            ):
                raise ValueError(
                    "TokenCounts.reasoning_output muss eine nicht "
                    "negative Ganzzahl sein"
                )
            if self.reasoning_output > self.output:
                raise ValueError(
                    "TokenCounts.reasoning_output darf output nicht "
                    "ueberschreiten (Unterkategorie, kein Summand)"
                )
        ephemeral = (
            self.cache_creation_ephemeral_5m,
            self.cache_creation_ephemeral_1h,
        )
        if any(v is not None for v in ephemeral):
            if any(v is None for v in ephemeral):
                raise ValueError(
                    "ephemere Cache-Unterkategorien nur gemeinsam "
                    "angeben"
                )
            if any(type(v) is not int or v < 0 for v in ephemeral):
                raise ValueError(
                    "ephemere Cache-Unterkategorien muessen nicht "
                    "negative Ganzzahlen sein"
                )
            if ephemeral[0] + ephemeral[1] != self.cache_creation:
                raise ValueError(
                    "ephemere Cache-Unterkategorien summieren nicht "
                    "auf cache_creation"
                )

    @property
    def total(self) -> int:
        return (
            self.fresh_input
            + self.cache_read
            + self.cache_creation
            + self.output
        )


@dataclass(frozen=True)
class UsageEvent:
    """Ein normalisierter Verbrauchsmesswert mit Herkunft.

    Enthaelt bewusst keine Bead-/Lauf-/Rollenzurechnung: die
    Verbindung zu Auftrag, Aufruf und Sitzung ist Aufgabe der
    Verbrauchsbilanz (ki-dev-ablauf-wu0.3), nicht dieses Messvertrags.
    """

    status: UsageStatus
    provider: str
    source: str
    counter_scope: CounterScope
    schema_version: str | None = None
    cli_version: str | None = None
    requested_model: str | None = None
    confirmed_model: str | None = None
    session_id: str | None = None
    request_id: str | None = None
    event_time: float | None = None
    observed_at: float | None = None
    tokens: TokenCounts | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.status, UsageStatus):
            raise TypeError(
                "UsageEvent.status muss ein UsageStatus sein"
            )
        if not self.provider:
            raise ValueError("UsageEvent.provider darf nicht leer sein")
        if not self.source:
            raise ValueError("UsageEvent.source darf nicht leer sein")
        if not isinstance(self.counter_scope, CounterScope):
            raise TypeError(
                "UsageEvent.counter_scope muss ein CounterScope sein"
            )
        if self.status in (UsageStatus.MEASURED, UsageStatus.PARTIAL):
            if self.tokens is None:
                raise ValueError(
                    "UsageEvent.tokens ist bei MEASURED/PARTIAL "
                    "erforderlich"
                )
        elif self.tokens is not None:
            raise ValueError(
                "UsageEvent.tokens ist nur bei MEASURED/PARTIAL erlaubt"
            )


def _unavailable(
    provider: str,
    source: str,
    scope: CounterScope,
    detail: str,
    **kwargs,
) -> UsageEvent:
    return UsageEvent(
        UsageStatus.UNAVAILABLE,
        provider,
        source,
        scope,
        detail=detail,
        **kwargs,
    )


def _nonneg_int(value: object) -> int | None:
    if type(value) is not int or value < 0:
        return None
    return value


def _describe_invalid(value: object) -> str:
    """Nur der Typname, nie der Wert selbst.

    Ausgabe-/Inhaltsgrenze (wu0.2-Akzeptanzkriterium 4): ein
    Fremdwert (auch ein Sentinel-Gespraechstext oder ein beliebig
    langer String) wird ausschliesslich durch Typ und den ohnehin
    festen Fehlergrund im umgebenden Text beschrieben -- nie durch
    einen Ausschnitt seines Inhalts, auch nicht gekuerzt.
    """
    return type(value).__name__


# Der gemeinsame Versionsstand begrenzt die unterstuetzten Formate.
# Andere ausgefuehrte Versionen liefern weiterhin nur PARTIAL.
_TOOL_VERSIONS = load_tool_versions()
_KNOWN_SUPPORTED_VERSIONS: dict[str, frozenset[str]] = {
    "claude": frozenset({_TOOL_VERSIONS["CLAUDE_VERSION"]}),
    "codex": frozenset({_TOOL_VERSIONS["CODEX_VERSION"]}),
}


def _measured_or_partial(
    provider: str, version: object, version_field: str
) -> tuple[UsageStatus, str]:
    """Messvertrag: "unbekannte Version ist kein implizit gueltiger
    Messwert". Ohne (oder mit nicht unterstuetzter) Version
    bleiben die Zahlen erhalten (kein Verwerfen), der Status sinkt
    aber von MEASURED auf PARTIAL."""
    if not isinstance(version, str) or not version:
        return (
            UsageStatus.PARTIAL,
            f"{version_field} unbekannt "
            f"({_describe_invalid(version)}); Messwert nicht als "
            "vollstaendig verifiziert eingestuft",
        )
    supported = _KNOWN_SUPPORTED_VERSIONS.get(provider, frozenset())
    if version not in supported:
        return (
            UsageStatus.PARTIAL,
            f"{version_field} ist keine unterstuetzte Version; "
            "Messwert nicht als vollstaendig verifiziert eingestuft",
        )
    return UsageStatus.MEASURED, ""


# --- Claude: CLI-Turnergebnis (``claude -p --output-format json``,
# das "result"-Ereignis; flache Felder, siehe
# executors/metering.py:_claude_usage). ---


def normalize_claude_cli_result(
    usage: object,
    *,
    cli_version: str | None = None,
    requested_model: str | None = None,
    session_id: str | None = None,
    observed_at: float | None = None,
) -> UsageEvent:
    # Ein CLI-Aufruf kann intern mehrere Modell-Requests umfassen
    # (z. B. Werkzeugnutzung); das "result"-Ereignis ist deren
    # Gesamtsumme, kein Einzel-Request (siehe CounterScope-Docstring).
    scope = CounterScope.CALL_TOTAL
    if not isinstance(usage, dict):
        return _unavailable(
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
        key: _nonneg_int(usage.get(key))
        for key in (
            "input_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
            "output_tokens",
        )
    }
    if any(value is None for value in fields.values()):
        return _unavailable(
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
    status, note = _measured_or_partial(
        "claude", cli_version, "cli_version"
    )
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
        return _unavailable(
            "codex",
            "cli_turn_completed",
            scope,
            "usage fehlt oder ist kein Objekt",
            cli_version=cli_version,
            requested_model=requested_model,
            session_id=session_id,
            observed_at=observed_at,
        )
    input_total = _nonneg_int(usage.get("input_tokens"))
    cached = _nonneg_int(usage.get("cached_input_tokens"))
    output = _nonneg_int(usage.get("output_tokens"))
    if (
        input_total is None
        or cached is None
        or output is None
        or cached > input_total
    ):
        return _unavailable(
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
    status, note = _measured_or_partial(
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
