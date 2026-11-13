"""Teil der Implementierungslaufzeit: Effects."""

from __future__ import annotations

from typing import cast

from ki_dev.adapter.contract import Reviewer, Worker
from ki_dev.adapter.executors.contract import Measure
from ki_dev.flow.binding import project
from ki_dev.flow_ops.implement.machine import (
    IMPLEMENT,
    WAITING_PHASES,
    ExecutionStopped,
    decode_run_state,
)
from ki_dev.flow_ops.implement.ops import decode_operation_event
from ki_dev.flow_ops.implement.record import RunData
from ki_dev.flow_ops.implement.run_machine import Operation
from ki_dev.flow_ops.implement.runtime_data import (
    _AGENT_ROLES,
    _decode_decision,
    _review_attempt,
    _task,
)
from ki_dev.flow_ops.implement.session_handoff import build_handoff
from ki_dev.runner.review_output import AgentProtocolError
from ki_dev.runner.safety import SafetyStop
from ki_dev.usage import UsageStatus


class Effects:
    def _metered_operation(
        self, state: RunData, pending: dict[str, object]
    ) -> object:
        if pending["kind"] not in _AGENT_ROLES:
            return self._execute_operation(state, pending)
        actor = self._actor(pending)
        if Measure.BUDGET not in actor.spec.measures:
            # Ohne deklarierte Messung bucht ki-dev nichts (manual,
            # mock): die Sitzung des Boten misst ki-dev nicht.
            return self._execute_operation(state, pending)
        call_id = pending.get("call_id")
        if not call_id:
            raise SafetyStop(
                "Agentenaufruf ohne persistierte Budgetreservierung"
            )
        try:
            value = self._execute_operation(state, pending)
        except Exception as exc:
            # Verbrauch zuerst verbuchen, ``finish()`` (loescht die
            # "ungeklaert"-Sperre aus ``reserve()``) erst danach: sonst
            # kann eine Reservierung zwischen beiden Schreibvorgaengen
            # -- oder nach einem Prozessabbruch dazwischen -- durch-
            # rutschen, obwohl ein PARTIAL-Beleg sie sperren muesste.
            try:
                self._record_turn_usage(call_id, actor)
            except Exception as usage_exc:
                raise usage_exc from exc
            self._ledger.finish(
                call_id,
                getattr(actor, "last_result", None),
                f"{type(exc).__name__}: {exc}",
            )
            if not isinstance(exc, AgentProtocolError):
                raise SafetyStop(str(exc)) from exc
            raise
        self._record_turn_usage(call_id, actor)
        self._ledger.finish(
            call_id, getattr(actor, "last_result", None), None
        )
        return value

    def _record_turn_usage(
        self, call_id: str, actor: Worker | Reviewer
    ) -> None:
        """Den vom Adapter aus dem echten Turnergebnis normalisierten
        UsageEvent verbuchen (ki-dev-ablauf-wu0.3): derselbe reale
        CLI-Turn, nicht ein Testfixture. Ein gueltiger, in sich
        konsistenter ``MEASURED``-CALL_TOTAL-Summenbeleg ohne Baseline
        loest laut Messvertrag (``usage.py``,
        ``usage_accounting.reconcile_call``) keinen falschen Konflikt
        aus, solange ``evidence_ref`` -- wie hier -- eindeutig an
        ``call_id`` haengt (siehe tests/test_usage_accounting.py,
        test_claude_call_total_summary_reconciles_with_legacy_usage).
        Das gilt NICHT pauschal fuer jeden CALL_TOTAL-Beleg: ein
        ``PARTIAL``-Beleg (z. B. nicht verifizierte CLI-Version) erzeugt
        ueber ``usage_accounting.counters()`` bewusst den blockierenden
        Gap ``measurement_incomplete`` -- das ist die bestehende,
        konservative Sicherheitsregel, kein Fehler dieser Funktion
        (siehe tests/test_usage_accounting.py,
        test_partial_call_total_keeps_counts_and_blocks_next_
        reservation).
        Fehlender/nicht messbarer Verbrauch ist fehlende Provenienz,
        keine widerspruechliche Bilanz, und bleibt deshalb unverbucht
        statt einen Fehler auszuloesen.
        """
        result = getattr(actor, "last_result", None)
        event = result.usage_event if result is not None else None
        if event is None or event.status not in (
            UsageStatus.MEASURED,
            UsageStatus.PARTIAL,
        ):
            return
        self._ledger.record_usage(
            call_id, event, f"turn:{call_id}", summary=True
        )

    def _safety_stop(
        self, state: RunData, detail: str
    ) -> dict[str, object]:
        """Technischer Schutzhalt: Kante ``execution_stopped`` des
        Ablaufs, Fortsetzungspunkt ist der aktuelle Zustand."""
        self._lauf.send("failed")
        run = decode_run_state(state["run_state"])
        update = self._transition(run, ExecutionStopped(detail))
        return self._guard_halt(state, update, detail)

    def _guard_halt(
        self,
        state: RunData,
        update: dict[str, object],
        detail: str,
    ) -> dict[str, object]:
        """Hülle eines Halts mit Ursache ``execution_guard``."""
        return self._write_handoff_if_stopped(
            state, {**update, "last_error": detail}, detail
        )

    def _write_handoff_if_stopped(
        self,
        state: RunData,
        update: dict[str, object],
        reason: str,
    ) -> dict[str, object]:
        """Persistiere die kompakte Sitzungsuebergabe fuer jeden Halt.

        Gilt fuer jede Eskalation (Pause des Laufs) und jeden
        wartenden Ablaufzustand -- unabhaengig davon, ob eine
        Maschinengrenze, ein Prozessfehler oder ein Reviewer-Urteil
        (``ESCALATE``/``NEEDS_DECISION``) den Halt ausgeloest hat.
        """
        next_run = decode_run_state(
            cast(dict[str, object], update["run_state"])
        )
        if (
            next_run.escalation is None
            and next_run.state.phase not in WAITING_PHASES
        ):
            return update
        handoff = build_handoff(
            self.store,
            _task(state),
            round_id=state["round_id"],
            phase=next_run.state.phase.value,
            reason=reason,
        )
        self.store.write_handoff(
            f"r{state['round_id']:04d}-rev{next_run.revision:06d}",
            handoff,
        )
        return update

    def _execute_operation(
        self, state: RunData, pending: dict[str, object]
    ) -> object:
        data = {
            **state,
            "task": _task(state),
            "operation_id": pending["id"],
            "attempt_id": _review_attempt(state, pending),
        }
        return self._operations.execute(
            cast(str, pending["kind"]), data
        )

    def _accept_artifact(
        self,
        state: RunData,
        pending: Operation,
        artifact: object,
    ) -> dict[str, object]:
        name = cast(str, pending["kind"])
        update, event_name = self._operations.accept(name, artifact)
        binding = IMPLEMENT.bindings[name]
        if binding.do != "review.decide":
            payload = project(artifact, binding.payload or {})
            event = decode_operation_event(event_name, payload)
            run = decode_run_state(state["run_state"])
            moved = self._transition(
                run,
                event,
                facts=self._operation_facts(
                    state, event_name, artifact
                ),
            )
            detail = artifact.get("detail")
            next_run = decode_run_state(moved["run_state"])
            if next_run.halted:
                detail = detail or artifact.get("summary")
            return self._write_handoff_if_stopped(
                state,
                {
                    **moved,
                    **update,
                    "protocol_error": None,
                    "last_error": detail,
                },
                detail or "Operation abgeschlossen",
            )
        run = decode_run_state(state["run_state"])
        decision_doc = cast(dict[str, object], artifact["decision"])
        decision = _decode_decision(decision_doc)
        self.store.write_message(cast(str, pending["id"]), decision_doc)
        update = self._apply_decision(state, run, decision)
        return {
            **update,
            "decision": decision_doc,
            "review_sequence": state["review_sequence"] + 1,
            "protocol_error": None,
        }
