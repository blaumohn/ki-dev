"""Gemeinsame technische Regionen; kennen keine Paketrollen."""

from __future__ import annotations

import copy
import tomllib
from collections.abc import Mapping
from datetime import UTC, datetime
from importlib.resources import files

from ki_dev.runner.limit_keys import RUN, profile_limit
from ki_dev.runner.limits import (
    EMPTY_FLOW_SCHEMA,
    QUOTA_WAIT_MARGIN_S,
    context_reason,
    limit_reasons,
    quota_wait_s,
    reserve_reason,
    reset_wait_s,
    role_limits,
)

Operation = dict[str, object]
_ROOT = "lauf"
ABLAUF = "ablauf"
GIVEN_UP = "aufgegeben"
"""Grund (``halt_reason``) eines ausdrücklich aufgegebenen Laufs."""


class AwaitingAnswer(Exception):
    """Die Übergabe ist ausgegeben, die Antwort fehlt noch (Bote): der
    Lauf hält in ``awaiting_input``; ``resume`` führt die Übergabe
    erneut aus."""


class ProcessError(Exception):
    """Der Executor-Aufruf ist mit einem erkannten Fehler beendet."""

    event = "process_error"


class ProtocolError(Exception):
    """Die Antwort verletzt den formalen Vertrag."""

    event = "protocol_error"

    def __init__(self, reason: str, answer_path: str) -> None:
        super().__init__(reason)
        self.answer_path = answer_path


class TurnFailed(Exception):
    """Der Executor ist gescheitert, der Verbrauch ist verbucht: der
    Lauf hält in ``stopped`` mit dieser Ursache (kein Traceback)."""

    event = "turn_failed"


class AgentFailed(TurnFailed):
    """Agentenfehler ohne Wiederholung bis zur menschlichen Freigabe."""

    event = "agent_failed"


class QuotaHalt(TurnFailed):
    """Kontolimit des Executors erreicht: Schutzhalt; nach ``resume``
    wird die vorbereitete Operation erneut gemessen."""

    event = "quota_exhausted"


class RunModel:
    """Ops der Regionen ``operation`` und ``halt``: die offene
    Operation. Ein Paket erweitert sie um die Wächter und Aktionen
    seines Ablaufs; sie lesen die Laufdaten (``data``) und die
    Grenzwerte des Laufs (``limits``, :mod:`ki_dev.runner.limits`)."""

    flow_limits: Mapping[str, object] = {}
    flow_limits_schema: Mapping[str, object] = EMPTY_FLOW_SCHEMA

    def __init__(
        self,
        pending: Operation | None = None,
        data: dict[str, object] | None = None,
        limits: Mapping[str, object] | None = None,
    ) -> None:
        self.pending = pending
        self.data = {} if data is None else data
        self.limits = {} if limits is None else dict(limits)
        self.halt_reason: str | None = None
        self.context_pauses: dict[str, dict[str, object]] = {}
        """Je Rolle ``count`` Pausen an der Kontextgrenze und
        ``session``, der Schlüssel der seither geltenden Sitzung."""
        self.quota_waited_s = 0
        """Bisher eingeplante Wartezeit auf Zurücksetzungen."""
        self.quota_wait: dict[str, object] | None = None
        """Offenes Warten (``role``, ``until`` in Unix-Sekunden)."""

    def is_running(self, machine: object) -> bool:
        """Region halt fährt (kein Halt)."""
        return machine.running.is_active  # type: ignore[attr-defined]

    def repeatable(self) -> bool:
        """Die offene Operation darf nach Prozessende erneut laufen."""
        return self.pending is not None and bool(
            self.pending["repeatable"]
        )

    def within_limits(self, measurement: Mapping) -> bool:
        """Die Messung liegt unter allen Grenzwerten des Laufs."""
        return not limit_reasons(measurement, self.limits)

    def pending_usage_unknown(self, measurement: Mapping) -> bool:
        """Der letzte Aufruf der offenen Operation endete mit
        unbekanntem Verbrauch; nur ihn kann der Abgleich schließen."""
        call_id = (self.pending or {}).get("call_id")
        return call_id is not None and call_id in measurement.get(
            "unknown_usage_calls", ()
        )

    def unchanged_since_start(self, unchanged: bool = False) -> bool:
        """Arbeitsbaum (und Beads einer Schreibrolle) seit Aufrufbeginn
        unverändert; geprüft in :mod:`ki_dev.runner.abandon`."""
        return unchanged

    def turn_not_started(self, not_started: bool = False) -> bool:
        """Der gescheiterte Agentenaufruf begann belegt keinen Turn;
        berechnet in :mod:`ki_dev.runner.pre_turn`."""
        return not_started

    def context_pause_due(self, measurement: Mapping) -> bool:
        """Allein die Kontextgrenze ist erreicht, und die Rolle darf
        noch pausieren."""
        reason = context_reason(measurement, self.limits)
        if reason is None:
            return False
        if limit_reasons(measurement, self.limits) != [reason]:
            return False
        role = measurement["role"]
        return self._pauses_used(role) < self._pauses_allowed(role)

    def note_context_pause(self, measurement: Mapping) -> None:
        """Pause zählen; die nächste Sitzung der Rolle ist neu."""
        role = measurement["role"]
        count = self._pauses_used(role) + 1
        # Die Operationskennung bleibt auch bei ``again`` eindeutig.
        self.context_pauses[role] = {
            "count": count,
            "session": f"{self.pending['id']}-{count}",
        }
        self.halt_reason = context_reason(measurement, self.limits)

    def _pauses_used(self, role: str) -> int:
        return self.context_pauses.get(role, {}).get("count", 0)

    def _pauses_allowed(self, role: str) -> int:
        own, _ = role_limits(self.limits, role)
        return own["max_context_pauses"]

    def quota_wait_due(self, measurement: Mapping) -> bool:
        """Allein die Kontingentreserve greift, und das Warten bis
        zur Zurücksetzung passt in ``quota_wait_max_s``."""
        wait = quota_wait_s(
            measurement, self.limits, self.quota_waited_s
        )
        return wait is not None

    def note_quota_wait(self, measurement: Mapping) -> None:
        """Wartezeit einplanen: Summe, offenes Warten und Grund.

        Die ganze eingeplante Wartezeit zählt sofort zu
        ``quota_waited_s``: Ein abgebrochenes Warten zählt voll
        gegen ``quota_wait_max_s`` und bleibt nach ``resume``
        erhalten."""
        self.quota_waited_s += quota_wait_s(
            measurement, self.limits, self.quota_waited_s
        )
        until = measurement["quota_resets_at"] + QUOTA_WAIT_MARGIN_S
        self.quota_wait = {"role": measurement["role"], "until": until}
        target = datetime.fromtimestamp(until, UTC)
        self.halt_reason = (
            f"{reserve_reason(measurement, self.limits)}; warte bis "
            f"{target:%Y-%m-%d %H:%M:%S} (UTC)"
        )

    def drop_quota_wait(self) -> None:
        """exit-Aktion von ``quota_waiting``
        (src/ki_dev/runner/run.toml), nach ``quota_wait_over`` und
        nach ``resume``: das offene Warten verwerfen
        (``quota_wait = None``); ``quota_waited_s`` bleibt."""
        self.quota_wait = None

    def note_stop(self, measurement: Mapping) -> None:
        """Alle erreichten Grenzen als Grund des Schutzhalts ablegen."""
        reasons = limit_reasons(measurement, self.limits)
        role = measurement["role"]
        used = self._pauses_used(role)
        own, where = role_limits(self.limits, role)
        allowed, key = profile_limit(own, where, "max_context_pauses")
        context = context_reason(measurement, self.limits)
        if context is not None and used >= allowed:
            reasons.append(
                f"Pausen verbraucht: {used} von {allowed}{key}"
            )
        exceeded = self._quota_wait_exceeded(measurement)
        if exceeded is not None:
            reasons.append(exceeded)
        self.halt_reason = "; ".join(reasons)

    def _quota_wait_exceeded(self, measurement: Mapping) -> str | None:
        """Grund, weshalb trotz Kontingentwartens gehalten wird: Die
        Wartezeit passt nicht mehr in ``quota_wait_max_s``."""
        if reserve_reason(measurement, self.limits) is None:
            return None
        allowed, key = profile_limit(
            self.limits["run"], RUN, "quota_wait_max_s"
        )
        wait = reset_wait_s(measurement)
        if (
            allowed == 0
            or wait is None
            or self.quota_waited_s + wait <= allowed
        ):
            return None
        return (
            f"Wartezeit {wait} s überschreitet quota_wait_max_s "
            f"(gewartet {self.quota_waited_s} s){key}"
        )

    def hold_operation(self, operation: Operation) -> None:
        self.pending = {**operation, "call_id": None}
        self.reset_error_counts()

    def reset_error_counts(self) -> None:
        if self.pending is not None:
            self.pending = {
                **self.pending,
                "process_retry": 0,
                "protocol_attempt": 0,
            }

    def _error_limit(self, name: str) -> int:
        try:
            return self.limits["run"][name]
        except KeyError as exc:
            raise ValueError(
                f"Konfigurationsfehler: limits.run.{name} fehlt"
            ) from exc

    def process_retries_left(self) -> bool:
        return (
            self.pending["process_retry"] + 1
            < self._error_limit("process_retries")
        )

    def protocol_attempts_left(self) -> bool:
        return (
            self.pending["protocol_attempt"] + 1
            < self._error_limit("protocol_attempts")
        )

    def count_process_retry(self) -> None:
        self.pending["process_retry"] += 1

    def count_protocol_attempt(self) -> None:
        self.pending["protocol_attempt"] += 1

    def unexpected_error(self, error: Exception | None = None) -> bool:
        return error is not None

    def note_error(self, error: Exception) -> None:
        if not isinstance(error, (ProcessError, ProtocolError)):
            self.halt_reason = f"{type(error).__name__}: {error}"
            return
        if isinstance(error, ProcessError):
            self.count_process_retry()
            count = self.pending["process_retry"]
            limit = self._error_limit("process_retries")
            label = "Prozessfehler"
        else:
            self.count_protocol_attempt()
            count = self.pending["protocol_attempt"]
            limit = self._error_limit("protocol_attempts")
            label = "Protokollfehler"
        self.halt_reason = f"{label} ({count}/{limit}): {error}"

    def begin_operation(self, call_id: str | None = None) -> None:
        """Absicht: die Wirkung beginnt (mit Budgetbuchung)."""
        self.pending = {**self.pending, "call_id": call_id}

    def note_failure(self, reason: str) -> None:
        """Ursache eines gescheiterten Executors als Grund des Halts."""
        self.halt_reason = reason

    def note_give_up(self) -> None:
        """Grund des Endes ohne Ergebnis (:mod:`.give_up`)."""
        self.halt_reason = GIVEN_UP

    def drop_operation(self) -> None:
        self.pending = None


def compose(run: Mapping, flow: Mapping) -> dict:
    """Lauf mit dem Ablauf als Region :data:`ABLAUF`."""
    doc = copy.deepcopy(dict(run))
    root = doc["states"][_ROOT]
    root["states"] = {
        ABLAUF: {"states": copy.deepcopy(flow["states"])},
        **root["states"],
    }
    return doc


def _load_doc() -> dict:
    text = (
        files("ki_dev.runner")
        .joinpath("run.toml")
        .read_text(encoding="utf-8")
    )
    return tomllib.loads(text)["statechart"]


RUN_DOC = _load_doc()
