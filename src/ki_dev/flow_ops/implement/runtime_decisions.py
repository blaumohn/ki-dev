"""Teil der Implementierungslaufzeit: Decisions."""

from __future__ import annotations

from dataclasses import replace
from typing import cast

from ki_dev.flow.model import Verdict
from ki_dev.flow_ops.implement.machine import (
    EVENT_TYPES,
    IMPLEMENT,
    AgentEscalation,
    ControllerChanges,
    ControllerEscalate,
    ControllerNeedsDecision,
    ControllerPass,
    Event,
    MachineEscalation,
    MachineState,
    ProtocolError,
    RunState,
    decode_run_state,
    encode_run_state,
    operation,
    operation_of,
)
from ki_dev.flow_ops.implement.ops import failed_checks
from ki_dev.flow_ops.implement.record import RunData
from ki_dev.flow_ops.implement.review_output import ReviewDecision
from ki_dev.flow_ops.implement.runtime_data import (
    _AGENT_ROLES,
    _WORKER_HALTS,
    _adapter_name,
    _halted_by_guard,
    _task,
)
from ki_dev.runner.stagnation import stagnation_reason


class Decisions:
    def _operation_facts(
        self, state: RunData, event_name: str, artifact: dict
    ) -> frozenset[str]:
        """Fakten für die Wächter von ``implement.toml`` nach einer
        Operation: ``run_changed`` für einen leeren Schritt bei
        vorhandenem Laufergebnis (Review statt gleichem Bauauftrag),
        ``worker_changed`` für den Halt des Workers (hat er vorher
        etwas geändert, geht die Runde durch Test-Tor und Review)."""
        if event_name == "step_result_captured":
            if artifact["run_changed"]:
                return frozenset({"run_changed"})
            return frozenset()
        if event_name not in _WORKER_HALTS:
            return frozenset()
        changed = self.evidence_collector.changed(
            _task(state), state["round_id"], state["round_base"]
        )
        return frozenset({"worker_changed"}) if changed else frozenset()

    def _apply_decision(
        self,
        state: RunData,
        run: RunState,
        decision: ReviewDecision,
    ) -> dict[str, object]:
        verdict = IMPLEMENT.verdict(decision.event)
        if verdict is Verdict.CHANGES:
            facts, guard_detail = self._changes_facts(run, decision)
            update = self._transition(
                run, ControllerChanges(decision.detail), facts=facts
            )
            if _halted_by_guard(update):
                return self._guard_halt(state, update, guard_detail)
            next_run = decode_run_state(
                cast(dict[str, object], update["run_state"])
            )
            if next_run.halted:
                return self._write_handoff_if_stopped(
                    state, update, decision.detail
                )
            return {
                **update,
                "round_id": state["round_id"] + 1,
                "open_objection": decision.detail,
                "round_base": None,
                "work_report": None,
                "evidence": None,
            }
        if verdict is Verdict.PASS:
            return self._pass(state, run)
        if verdict is Verdict.NEEDS_DECISION:
            return self._write_handoff_if_stopped(
                state,
                self._transition(
                    run, ControllerNeedsDecision(decision.detail)
                ),
                decision.detail,
            )
        return self._write_handoff_if_stopped(
            state,
            self._transition(run, ControllerEscalate(decision.detail)),
            decision.detail,
        )

    def _pass(self, state: RunData, run: RunState) -> dict[str, object]:
        """PASS mit dem Fakt ``checks_failed`` für das Test-Tor von
        ``implement.toml``: rote Prüfungen der Runde halten den Lauf
        für den Menschen an, statt zu integrieren."""
        failed = failed_checks(state["evidence"])
        if not failed:
            return self._transition(run, ControllerPass())
        update = self._transition(
            run, ControllerPass(), facts=frozenset({"checks_failed"})
        )
        detail = (
            f"Review PASS bei roter Prüfung: {', '.join(failed)}. "
            "Ein Mensch entscheidet: Bead ändern und/oder "
            "resume --answer."
        )
        return self._write_handoff_if_stopped(
            state, {**update, "last_error": detail}, detail
        )

    def _changes_facts(
        self, run: RunState, decision: ReviewDecision
    ) -> tuple[frozenset[str], str]:
        """Fakten aus Laufdaten außerhalb des Maschinenzustands
        (Verbrauchsbuch, Beanstandungsverlauf) für die Wächter
        ``changes_refused`` und ``stagnation`` von
        ``implement.toml``.

        Der Ablauf prüft ``changes_refused`` vor ``stagnation``;
        der zurückgegebene Text beschreibt den ersten zutreffenden."""
        limits = self._ledger.limits()
        if run.state.counters.changes_round >= (
            limits.max_failed_corrections
        ):
            return frozenset({"changes_refused"}), (
                "Korrekturen wiederholt abgelehnt; "
                "Ursache/Loesungsansatz vor weiterem Bau klaeren. "
                + decision.detail
            )
        reason = stagnation_reason(
            self.store,
            verdict=IMPLEMENT.verdict(decision.event),
            requirement_ref=decision.requirement_ref,
            limit=limits.max_stagnant_changes,
        )
        if reason is not None:
            return frozenset({"stagnation"}), reason
        return frozenset(), decision.detail

    def _protocol_failure(
        self, state: RunData, detail: str
    ) -> dict[str, object]:
        self._lauf.send("failed")
        run = decode_run_state(state["run_state"])
        update = self._transition(run, ProtocolError(detail))
        return self._write_handoff_if_stopped(
            state,
            {**update, "protocol_error": detail, "last_error": detail},
            detail,
        )

    def _process_failure(
        self, state: RunData, detail: str
    ) -> dict[str, object]:
        self._lauf.send("failed")
        run = decode_run_state(state["run_state"])
        # Welches Ereignis das Scheitern ist, sagt die Operation des
        # Ablaufs (`failure`), nicht der Ausführer.
        failed = operation_of(run.state, run.limits)
        if failed is None or failed.failure is None:
            raise RuntimeError(
                f"Operation in {run.state.phase.value} ohne failure "
                f"scheiterte: {detail}"
            )
        event = EVENT_TYPES[failed.failure](detail)
        update = self._transition(run, event)
        next_run = decode_run_state(
            cast(dict[str, object], update["run_state"])
        )
        next_kind = operation(next_run.state, next_run.limits)
        prepares = next_kind == "prepare"
        return self._write_handoff_if_stopped(
            state,
            {
                **update,
                "round_base": None if prepares else state["round_base"],
                "last_error": detail,
            },
            detail,
        )

    def _transition(
        self,
        run: RunState,
        event: Event,
        *,
        facts: frozenset[str] = frozenset(),
        adapter: str | None = None,
    ) -> dict[str, object]:
        """Ablauf fortschreiben, über die eine Maschine des Laufs: was
        das im Lauf auslöst (Pause bei Eskalation, Warten, Ende), nimmt
        die Bibliothek mit. Ohne ``adapter`` liefert der Adapter der
        Agentenoperation des Quellzustands das Ereignis."""
        result = self._lauf.advance(
            run,
            event,
            facts=facts,
            adapter=adapter or self._adapter_of(run),
        )
        return self._replace_run(run, result.state, result.escalation)

    def _adapter_of(self, run: RunState) -> str:
        """Wer das Ereignis geliefert hat: der Adapter der Agenten-
        operation des Quellzustands, sonst ki-dev selbst."""
        kind = operation(run.state, run.limits)
        if kind not in _AGENT_ROLES:
            return "ki-dev"
        return _adapter_name(self._actor({"kind": kind}))

    @staticmethod
    def _replace_run(
        run: RunState,
        state: MachineState,
        escalation: AgentEscalation | MachineEscalation | None,
    ) -> dict[str, object]:
        changed = replace(
            run,
            revision=run.revision + 1,
            state=state,
            escalation=escalation,
        )
        return {"run_state": encode_run_state(changed)}
