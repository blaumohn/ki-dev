"""Aufrufe reservieren, abschließen und gegen Laufgrenzen prüfen."""

from __future__ import annotations

import logging
from dataclasses import asdict, replace
from pathlib import Path

from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.flow.binding import validate
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner import call_usage
from ki_dev.runner.call_records import (
    load_call_result,
    load_result,
    load_start,
    usage_unknown,
)
from ki_dev.runner.limits import limit_reasons
from ki_dev.runner.safety import (
    SafetyLimits,
    SafetyStop,
    validate_usage,
)
from ki_dev.usage import UsageEvent
from ki_dev.usage_accounting import (
    UPPER_BOUND_NOTE,
    CallUsage,
    UsageAttribution,
    UsageReport,
    started,
)

# Fortschritt fuer ``ki-dev -f implement --verbose``.
_log = logging.getLogger("ki_dev.run")


class CallLedger:
    def __init__(self, store: RunStore) -> None:
        self.store = store

    def reserve(
        self,
        call_id: str,
        operation: str,
        metered: bool,
        provider: str | None = None,
        *,
        attribution: UsageAttribution | None = None,
        limits: SafetyLimits | None = None,
        group: object = None,
    ) -> None:
        """Reservierung eines Aufrufs (Wirkung vor ``start``).

        Schreibt nur. Die Entscheidung trifft der Wächter
        ``within_limits`` der Lauf-Maschine mit ``totals()``.
        ``limits`` setzt nur ein Aufrufer, der
        dieselbe Prüfung unter dem Sperrschloss selbst vornimmt.
        """
        if group is not None:
            validate(
                group, {"type": "string", "pattern": r"\S"},
                "usage_group",
            )
        _log.info(
            "Aufruf %s startet (%s)", operation, provider or "lokal"
        )
        directory = self.store.run_dir / "calls"
        directory.mkdir(parents=True, exist_ok=True)
        with self.store.usage_lock():
            if limits is not None:
                self._admit(operation, limits)
            # Reservierungsreihenfolge ausdrücklich festhalten: Die
            # Aufruf-ID trägt ein zufälliges Suffix. Altdateien ohne
            # ``seq`` zählen mit, neue Aufrufe liegen dahinter.
            seq = len(list(directory.glob("*-start.json"))) + 1
            self._write(
                call_id,
                "start",
                {
                    "seq": seq,
                    "operation": operation,
                    "metered": metered,
                    "provider": provider,
                    **({"group": group} if group is not None else {}),
                    "attribution": (
                        asdict(attribution) if attribution else None
                    ),
                },
            )

    def totals(
        self, *, include_groups: bool = False,
    ) -> dict[str, object]:
        """Summen des Laufs: ``calls``, ``tokens``, ``cost_usd`` und
        ``gaps`` (ungeklärte Reservierung, unbekannter oder
        unvollständiger Verbrauch); mit der Obergrenze verbuchte
        Aufrufe zählen mit diesen Kosten ohne Tokens und stehen unter
        ``upper_bound_calls``, beendete Aufrufe mit unbekanntem
        Verbrauch unter ``unknown_usage_calls``. Misst nur, vergleicht
        nichts (Regel 4); die Grenzen prüft der Wächter des Laufs.
        Für Berichte zusätzlich frische Tokens je Aufrufgruppe."""
        starts = sorted(
            (self.store.run_dir / "calls").glob("*-start.json")
        )
        gaps: list[str] = []
        unknown: list[str] = []
        calls = 0
        operations = {}
        groups = {}
        for path in starts:
            call_id = path.name.removesuffix("-start.json")
            start = load_start(self.store, call_id)
            if include_groups and (group := start.get("group")):
                operation = start["operation"]
                groups[operation] = group
                operations[call_id] = operation
            result_path = path.with_name(
                path.name.replace("-start.json", "-result.json")
            )
            if not result_path.exists():
                calls += 1
                gaps.append(
                    "Verbrauch eines begonnenen Aufrufs ist ungeklaert"
                )
                continue
            result = load_result(self.store, call_id)
            if started(result):
                calls += 1
            usage = result.get("usage")
            if usage_unknown(start, result):
                unknown.append(call_id)
                gaps.append(
                    "Verbrauch eines Agentenaufrufs unbekannt; "
                    "kein weiterer Aufruf ohne Abgleich"
                )
            if usage:
                try:
                    validate_usage(usage)
                except SafetyStop as exc:
                    gaps.append(str(exc))
                    continue
                if (
                    start.get("provider") == "claude-cli"
                    and "cost_usd" not in usage
                ):
                    gaps.append("Claude-Kostennachweis fehlt")
        report = self._usage_report()
        start_ids = {
            path.name.removesuffix("-start.json") for path in starts
        }
        tokens_by_group: dict[str, int] = {}
        bounded = []
        for call in report.calls:
            if call.upper_bound_usd is not None:
                bounded.append({
                    "call_id": call.call_id,
                    "cost_usd": call.upper_bound_usd,
                    "note": UPPER_BOUND_NOTE,
                })
            elif call.call_id in operations:
                group = groups[operations[call.call_id]]
                tokens_by_group[group] = (
                    tokens_by_group.get(group, 0) + call.fresh
                )
            # attribution_missing/start_missing sind fehlende
            # Provenienz, keine widerspruechliche Bilanz -- sie
            # bleiben im Bericht sichtbar, sperren aber keine
            # weitere Reservierung.
            blocking = set(call.gaps) - {
                "attribution_missing",
                "start_missing",
            }
            if blocking:
                gaps.append(
                    "Verbrauchsabgleich unvollstaendig: "
                    + ", ".join(sorted(blocking))
                )
        totals = {
            "calls": calls,
            "tokens": report.fresh,
            "cost_usd": sum(
                call.cost_usd for call in report.calls
                if call.call_id in start_ids
            ),
            "gaps": list(dict.fromkeys(gaps)),
        }
        if tokens_by_group:
            totals["tokens_by_group"] = tokens_by_group
        if bounded:
            totals["upper_bound_calls"] = bounded
        if unknown:
            totals["unknown_usage_calls"] = unknown
        return totals

    def _admit(self, operation: str, limits: SafetyLimits) -> None:
        totals = self.totals()
        reasons = limit_reasons(
            {"role": operation, **totals},
            {"run": asdict(limits), "role": {}},
        )
        if reasons:
            raise SafetyStop("; ".join(reasons))

    def finish(
        self,
        call_id: str,
        result: TurnResult | None,
        error: str | None,
    ) -> None:
        """Ergebnis des Aufrufs speichern, nie einen Abschluss."""
        document = self._completion(call_id, result, error)
        with self.store.usage_lock():
            self._write(call_id, "result", document)

    def _completion(
        self,
        call_id: str,
        result: TurnResult | None,
        error: str | None,
    ) -> dict[str, object]:
        """Inhalt des Nachweises für einen beendeten Aufruf."""
        if result is not None:
            # Ein ungültiger Beleg wird unverändert gespeichert:
            # ``totals()`` macht daraus eine Lücke und hält an.
            usage = result.usage or {}
            denied = ", ".join(result.denied_tools)
            _log.info(
                "Aufruf %s: %s, %.0f s, Runden %s, %s USD%s%s",
                call_id.split("-")[1],
                result.status.value,
                result.duration_s,
                usage.get("num_turns", "?"),
                usage.get("cost_usd", "?"),
                f", {(error or result.error)[:200]}"
                if error or result.error
                else "",
                f", verweigerte Werkzeuge: {denied}" if denied else "",
            )
        return {
            "status": result.status.value if result else "local",
            # Ohne Prozessstart (Startfehler, Ablehnung oder
            # aufgebrauchte Frist vor dem Turn) kein Verbrauch.
            "started": result is None or not (
                result.pre_turn_failure
                or result.status is TurnStatus.START_ERROR
            ),
            "duration_s": result.duration_s if result else None,
            "usage": result.usage if result else None,
            **(
                {"session_cost_usd": result.usage["cost_usd"]}
                if result and result.usage
                and "cost_usd" in result.usage
                and self._is_claude(call_id) else {}
            ),
            "error": error or (result.error if result else None),
            **(
                {"denied_tools": list(result.denied_tools)}
                if result and result.denied_tools else {}
            ),
        }

    def record_usage(
        self,
        call_id: str,
        event: UsageEvent,
        evidence_ref: str,
        *,
        summary: bool = False,
        baseline: UsageEvent | None = None,
    ) -> None:
        """Attach compact evidence without resolving an unknown
        external effect.

        Kumulative Zähler brauchen eine belegte Basis derselben Sitzung.
        Codex-CLI-Summen erhalten sie aus vorher persistierten Belegen.
        Sie beschreiben das Aufrufintervall, keine Einzelrequests.
        """
        call_usage.record_usage(
            self.store, call_id, event, evidence_ref,
            summary=summary, baseline=baseline,
        )

    def usage_report(
        self,
        *,
        family_id: str | None = None,
        family_revision: str | None = None,
    ) -> UsageReport:
        """Read one consistent projection; family reports include all
        local runs."""
        return call_usage.usage_report(
            self.store, _claude_call_cost, family_id=family_id,
            family_revision=family_revision,
        )

    def _usage_report(self) -> UsageReport:
        return call_usage.load_report(self.store, _claude_call_cost)

    def _is_claude(self, call_id: str) -> bool:
        return call_usage.is_claude(self.store, call_id)

    def reconcile(self, call_id: str, artifact: object) -> None:
        start = load_start(self.store, call_id)
        if not start["metered"]:
            self._settle(
                call_id, start, self._completion(call_id, None, None)
            )
            return
        usage = (
            artifact.get("usage")
            if isinstance(artifact, dict)
            else None
        )
        validate_usage(usage)
        if (
            start.get("provider") == "claude-cli"
            and "cost_usd" not in usage
        ):
            raise SafetyStop("Claude-Abgleich braucht cost_usd")
        result = TurnResult(
            TurnStatus.OK, None, "", "", (), 0.0, usage=usage,
        )
        self._settle(
            call_id, start, self._completion(call_id, result, None)
        )

    def abandon(self, call_id: str, bound_usd: float | None) -> None:
        """Abgebrochenen Aufruf ohne Änderung abschließen: ungemessen
        ohne Buchung, ``claude-cli`` mit der Obergrenze ``bound_usd``
        (die CLI hält sie je Aufruf ein); sonst bleibt die Lücke."""
        start = load_start(self.store, call_id)
        if not start["metered"]:
            self._settle(
                call_id, start, self._completion(call_id, None, None)
            )
            return
        if start.get("provider") != "claude-cli" or bound_usd is None:
            raise RunStoreError(
                "Obergrenze unbestimmbar für Anbieter "
                f"{start.get('provider')}; Ergebnis abgleichen mit "
                "--reconcile-result DATEI"
            )
        self._settle(call_id, start, {
            "status": "abandoned", "started": True, "usage": None,
            "upper_bound": {"cost_usd": bound_usd},
        })

    def _settle(
        self, call_id: str, start: dict, document: dict[str, object],
    ) -> None:
        """Abgleich speichern: als Ergebnis, wenn der Aufruf keines hat;
        neben einem Ergebnis mit unbekanntem Verbrauch als Abschluss.
        Maßgeblich ist das Ergebnis selbst, damit eine Wiederholung
        dieselbe Datei trifft. Jedem anderen Ergebnis widerspricht der
        Abgleich (write-once)."""
        with self.store.usage_lock():
            calls = self.store.run_dir / "calls"
            finished = (calls / f"{call_id}-result.json").exists()
            settled = finished and usage_unknown(
                start, load_call_result(self.store, call_id)
            )
            self._write(
                call_id, "settlement" if settled else "result", document
            )

    def _write(self, call_id: str, suffix: str, value: object) -> None:
        if not call_id or Path(call_id).name != call_id:
            raise RunStoreError("ungueltiger Aufrufbezug")
        path = self.store.run_dir / "calls" / f"{call_id}-{suffix}.json"
        self.store._write_once(path, value)


def _claude_call_cost(
    call: CallUsage, start: dict | None, result: dict | None,
    records: list[dict], session_costs: dict[str, float],
) -> CallUsage:
    if not start or start.get("provider") != "claude-cli" or not result:
        return call
    usage = result.get("usage")
    if not usage or "cost_usd" not in usage:
        return call
    raw = result.get("session_cost_usd", usage["cost_usd"])
    sessions = {
        record["event"]["session_id"] for record in records
        if record["summary"] and record["event"]["session_id"]
    }
    session = next(iter(sessions)) if len(sessions) == 1 else None
    previous = session_costs.get(session, 0.0)
    if session and raw < previous:
        raise SafetyStop(
            f"Lauf {call.run_id}, Sitzung {session}: "
            f"Claude-Kostensumme gesunken von {previous} auf {raw} USD"
        )
    if session:
        session_costs[session] = raw
    return replace(
        call, cost_usd=raw - previous if session else raw,
        session_cost_usd=raw, cost_session_missing=session is None,
    )
