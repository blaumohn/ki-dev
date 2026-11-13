"""Teil der Implementierungslaufzeit: Guards."""

from __future__ import annotations

from typing import cast

from ki_dev.adapter.contract import Reviewer, Worker
from ki_dev.adapter.executors.contract import (
    ContextStatus,
    Measure,
    QuotaStatus,
)
from ki_dev.flow_ops.implement.record import RunData
from ki_dev.flow_ops.implement.runtime_data import (
    _AGENT_ROLES,
    _measured,
    _origin,
    _quota_reserve_reason,
)
from ki_dev.run_store import RunStoreError
from ki_dev.runner.meter import quota_missing_reason
from ki_dev.runner.safety import SafetyStop
from ki_dev.usage_accounting import UsageAttribution, UsagePurpose


class Guards:
    def _reserve(
        self,
        state: RunData,
        pending: dict[str, object],
        actor: Worker | Reviewer,
        call_id: str,
    ) -> None:
        """Aufruf im Laufbudget buchen (deklarierte Messung
        ``budget``)."""
        self._ledger.reserve(
            call_id,
            cast(str, pending["id"]),
            True,
            actor.spec.transport,
            attribution=self._usage_attribution(state, pending, actor),
            limits=self._ledger.limits(),
        )

    def _actor(self, pending: dict[str, object]) -> Worker | Reviewer:
        if pending["kind"] == "work":
            return self.worker
        return self.reviewer

    def _call_guards(
        self, role: str, actor: Worker | Reviewer
    ) -> str | None:
        """Alle zutreffenden Pausengruende vor einem Aufruf gemeinsam
        ausgeben, keine Kurzschluss-Auswertung: eine erreichte
        Kontextgrenze verdeckt nicht, dass auch das Kontingent knapp
        ist, und umgekehrt (ki-dev-ablauf-dqv)."""
        blockers = [
            blocker
            for blocker in (
                self._context_guard(role, actor),
                self._quota_guard(role, actor),
            )
            if blocker is not None
        ]
        return "; ".join(blockers) if blockers else None

    def _context_guard(
        self, role: str, actor: Worker | Reviewer
    ) -> str | None:
        """Kontextgrenze technisch pruefen, bevor ein Aufruf reserviert
        wird (ki-dev-ablauf-agu).

        Der Adapter liefert nur einen Messwert; Freigabe und Halt
        entscheidet ausschliesslich diese Orchestrierung, nie eine
        Selbsteinschaetzung des Agenten. Der Waechter gilt nur, wenn
        der Executor ``context`` deklariert (z. B. nicht Codex); dann
        ist die Messung Pflicht: ``UNAVAILABLE`` und ``UNSUPPORTED``
        sind Blocker, ein unbelegter Kontext gilt nicht als klein.

        Ein fehlendes Rollenbudget ist unabhaengig vom Kontextstatus
        keine gueltige Konfiguration: es steuert auch den nativen
        Timeout und die Verbrauchserfassung im Adapter (siehe
        ``CliAdapter.send_turn``/``claude_result``/``codex_result``).
        Ein fehlender Messwert darf das deshalb nicht stillschweigend
        uebertoenen; die Pruefung steht vor jeder Fallunterscheidung
        nach Kontextstatus.

        Eine Sitzung, die erst dieser Aufruf anlegt (``session_id``
        ``None``), hat noch keinen Kontext; zu messen gibt es nichts.
        """
        if Measure.CONTEXT not in actor.spec.measures:
            return None
        agent = _measured(actor)
        if agent.budget is None:
            raise ValueError(
                f"{role} (executor={actor.spec.name}, "
                f"session={agent.session_id}): TurnBudget fehlt; "
                "Timeout und Verbrauchserfassung waeren ungueltig"
            )
        if agent.session_id is None:
            return None
        measurement = agent.executor.measure_context(agent.session_id)
        origin = _origin(role, actor)
        if measurement.status is not ContextStatus.MEASURED:
            detail = measurement.detail or measurement.status.value
            return (
                f"Kontextmessung fuer {origin} fehlt: {detail}; "
                "kein Aufruf ohne Nachweis"
            )
        if measurement.tokens >= agent.budget.max_context_tokens:
            return (
                f"Kontextgrenze erreicht fuer {origin}: gemessen "
                f"{measurement.tokens} >= Grenze "
                f"{agent.budget.max_context_tokens} "
                f"(Quelle: {measurement.status.value})"
            )
        return None

    def _quota_guard(
        self, role: str, actor: Worker | Reviewer
    ) -> str | None:
        """Fuenfstundenkontingent technisch pruefen, bevor ein Aufruf
        reserviert wird (ki-dev-ablauf-hju, ueberarbeitet in dqv).

        Zwei unabhaengige, gemeinsam ausgegebene Pausengruende, keine
        Kurzschluss-Auswertung (eine Pruefung kann die andere nicht
        verdecken):

        1. Aufgaben-Delta-Budget (``actor.budget.
           max_usage_delta_percentage_points``, pro Rolle): wie viele
           Prozentpunkte das beobachtete, kontoweite
           Fuenfstundenkontingent seit der Baseline dieser Rolle
           gewachsen ist (``QuotaBaseline.delta_percent``). Ein
           konservatives Pausesignal, keine exakte Zurechnung --
           paralleler fremder Verbrauch auf demselben Konto zaehlt mit.
        2. Zentrale Schutzreserve (``safety_limits.
           min_remaining_percent``): haelt an, sobald fuer diese Rolle
           kaum noch Kontingent uebrig ist, unabhaengig vom
           Aufgabenbudget.

        Beides ist eine Pause-Schwelle vor dem naechsten Aufruf, keine
        harte Echtzeitgrenze: ein einzelner Aufruf kann sie
        ueberschreiten, da er nicht unterbrochen werden kann.

        Der Waechter gilt nur, wenn der Executor ``quota`` deklariert.
        Dann gibt ausser einem tatsaechlichen Messwert nur ``PENDING``
        (noch kein Turn im Fenster) einen Aufruf frei: ``UNSUPPORTED``
        und ``UNAVAILABLE`` blockieren und werden als eigene, von
        "Budget erschoepft" klar unterschiedene Ursache gemeldet.

        ``self._ledger.limits()`` kann bei einem Altlauf ohne
        ``min_remaining_percent`` im Manifest ``SafetyStop`` werfen;
        anders als bei ``_ledger.reserve`` gibt es hier keinen
        umschliessenden ``try/except`` in ``_progress_operation``, die
        Ausnahme wird deshalb hier selbst in einen Blocker-Text
        uebersetzt statt unbehandelt aus dem Graph-Tick zu entkommen.
        """
        if Measure.QUOTA not in actor.spec.measures:
            return None
        agent = _measured(actor)
        try:
            limits = self._ledger.limits()
        except SafetyStop as exc:
            return str(exc)
        measurement = agent.executor.measure_quota(agent.session_id)
        origin = _origin(role, actor)
        if measurement.status is QuotaStatus.PENDING:
            return None
        if measurement.status is not QuotaStatus.MEASURED:
            return quota_missing_reason(origin, measurement)
        reasons = [
            reason
            for reason in (
                _quota_reserve_reason(origin, measurement, limits),
                self._quota_delta_reason(
                    origin, measurement, role, agent.budget
                ),
            )
            if reason is not None
        ]
        return "; ".join(reasons) if reasons else None

    def _quota_delta_reason(
        self,
        origin: str,
        measurement: object,
        role: str,
        budget: object,
    ) -> str | None:
        try:
            delta = self._quota_baseline.delta_percent(
                role, measurement.used_percent, measurement.resets_at
            )
        except RunStoreError as exc:
            return f"Kontingent-Basislinie fuer {origin}: {exc}"
        allowed = budget.max_usage_delta_percentage_points
        if delta < allowed:
            return None
        return (
            f"Aufgaben-Delta-Budget erreicht fuer {origin}: "
            f"beobachteter kontoweiter Verbrauch seit Rollenbaseline "
            f"im aktuellen Fenster {delta:g} Prozentpunkte >= Budget "
            f"{allowed:g}"
        )

    def _usage_attribution(
        self, state, pending, actor
    ) -> UsageAttribution:
        # Explicit task identity, never inferred from prose or graph
        # revision.
        binding = self.store.load_manifest().get("usage_task", {})
        if pending["kind"] == "review":
            purpose = UsagePurpose.REVIEW
        elif state["round_id"] > 1:
            purpose = UsagePurpose.REPAIR
        else:
            purpose = UsagePurpose.IMPLEMENTATION
        return UsageAttribution(
            bead_id=binding.get("bead_id"),
            task_revision=binding.get("task_revision"),
            family_id=binding.get("family_id"),
            family_revision=binding.get("family_revision"),
            parent_bead_id=binding.get("parent_bead_id"),
            role=_AGENT_ROLES[pending["kind"]],
            purpose=purpose,
            session_id=getattr(actor, "session_id", None),
        )
