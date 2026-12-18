"""Messung vor der Wirkung: Kontext, Kontingent und Budgetsummen.

Messen liest Sitzungsdaten des Executors und ist deshalb eine Wirkung
(Regel 4), keine Aktion der SM. Sie läuft zwischen ``hold`` und
``start`` und kommt als Ereignis ``measured`` zurück
(:data:`~ki_dev.runner.limits.MEASUREMENT_SCHEMA`). Der Adapter misst
nur; Grenzwerte vergleicht der Wächter ``within_limits`` der SM.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping
from typing import cast

from ki_dev.adapter.contract import Measurable, TurnExecutor
from ki_dev.adapter.executors.contract import (
    ContextStatus,
    Measure,
)
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.quota_baseline import QuotaBaseline


class Meter:
    """Misst die Sitzung des Executors einer Rolle."""

    def __init__(
        self,
        store: RunStore,
        executors: Mapping[str | None, TurnExecutor],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.executors = executors
        self.clock = clock

    def measure(
        self,
        role: str | None,
        executor: TurnExecutor | None = None,
        quota: TurnExecutor | None = None,
    ) -> dict[str, object] | None:
        """Messung für ``role``; ``None``, wenn der Zustand keine Rolle
        hat (keine Agentengrenzen) oder der Executor keine Messung
        deklariert (oder fehlt: den Fehler meldet die Übergabe)."""
        # Ohne Angabe gilt die Sitzung der Rolle, für das Kontingent
        # die des Aufrufs.
        if executor is None:
            executor = self.executors.get(role)
        if role is None or executor is None:
            return None
        if not executor.spec.measures:
            return None
        measures = executor.spec.measures
        session = cast(Measurable, executor)
        origin = _origin(role, executor)
        result: dict[str, object] = {
            "role": role, "measured_at": int(self.clock()),
        }
        gaps: list[str] = []
        if Measure.CONTEXT in measures:
            result["context"] = self._context(session, origin, gaps)
        if Measure.QUOTA in measures:
            source = quota or executor
            result.update(self._quota(
                cast(Measurable, source), role,
                _origin(role, source), gaps,
            ))
        if Measure.BUDGET in measures:
            totals = CallLedger(self.store).totals()
            gaps.extend(cast(list[str], totals.pop("gaps")))
            # Nur Kennzeichnung; die Kosten stehen schon in cost_usd.
            totals.pop("upper_bound_calls", None)
            result.update(totals)
        elif Measure.CALLS in measures:
            totals = CallLedger(self.store).totals()
            result["calls"] = totals["calls"]
            gaps.extend(cast(list[str], totals["gaps"]))
            # Die Lücke kann von einem budgetierten Executor stammen,
            # den ``resume --adapter`` seither ersetzt hat.
            if "unknown_usage_calls" in totals:
                result["unknown_usage_calls"] = totals[
                    "unknown_usage_calls"
                ]
        result["gaps"] = gaps
        return result

    def _context(
        self, session: Measurable, origin: str, gaps: list[str]
    ) -> int | None:
        measurement = session.measure_context()
        if measurement is None:
            return None
        if measurement.status is not ContextStatus.MEASURED:
            detail = measurement.detail or measurement.status.value
            gaps.append(
                f"Kontextmessung für {origin} fehlt: {detail}; "
                "kein Aufruf ohne Nachweis"
            )
            return None
        if measurement.tokens is None:
            gaps.append(
                f"Kontextmessung für {origin} fehlt: unvollständiger "
                "Messwert; kein Aufruf ohne Nachweis"
            )
            return None
        return measurement.tokens

    def _quota(
        self,
        session: Measurable,
        role: str | None,
        origin: str,
        gaps: list[str],
    ) -> dict[str, object]:
        """Kontingentfelder der Messung. ``PENDING`` ist ungemessen;
        ein kontoweiter Wert (``ACCOUNT``) trägt sein Alter, aber keine
        Rollenbaseline. Die Richtlinie wendet ``limit_reasons`` an."""
        measurement = session.measure_quota()
        quota: dict[str, object] = {
            "quota_left": None,
            "quota_delta": None,
            "quota_unmeasured": (
                measurement.status is QuotaStatus.PENDING
            ),
        }
        if measurement.status is QuotaStatus.PENDING:
            return quota
        if measurement.status not in (
            QuotaStatus.MEASURED, QuotaStatus.ACCOUNT,
        ) or not _plausible(measurement):
            gaps.append(quota_missing_reason(origin, measurement))
            return quota
        used = cast(float, measurement.used_percent)
        quota["quota_resets_at"] = measurement.resets_at
        quota["quota_left"] = min(100.0, max(0.0, 100.0 - used))
        if measurement.status is QuotaStatus.ACCOUNT:
            age = self.clock() - cast(int, measurement.measured_at)
            quota["quota_age_s"] = max(0, int(age))
            return quota
        try:
            delta = QuotaBaseline(self.store).delta_percent(
                str(role),
                used,
                cast(int, measurement.resets_at),
            )
        except RunStoreError as exc:
            gaps.append(f"Kontingent-Basislinie für {origin}: {exc}")
            return quota
        quota["quota_delta"] = max(0.0, delta)
        return quota


def _plausible(measurement: QuotaMeasurement) -> bool:
    """Vollständiger Messwert in 0..100 mit ganzzahligem Fenster."""
    used = measurement.used_percent
    return (
        type(used) in (int, float)
        and math.isfinite(cast(float, used))
        and 0 <= cast(float, used) <= 100
        and type(measurement.resets_at) is int
    )


def quota_missing_reason(origin: str, measurement: object) -> str:
    detail = f": {measurement.detail}" if measurement.detail else ""  # type: ignore[attr-defined]
    return (
        f"Fuenfstundenkontingent-Messwert fuer {origin} fehlt "
        f"({measurement.status.value}){detail}; kein Aufruf ohne "  # type: ignore[attr-defined]
        "Nachweis"
    )


def _origin(role: str | None, executor: TurnExecutor) -> str:
    session = getattr(executor, "session_id", None) or "neu"
    return f"{role} (executor={executor.spec.name}, session={session})"
