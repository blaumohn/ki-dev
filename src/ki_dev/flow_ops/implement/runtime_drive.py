"""Teil der Implementierungslaufzeit: Drive."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import cast

from ki_dev.adapter.contract import AgentTurnError, AnswerPending
from ki_dev.adapter.executors.contract import Measure
from ki_dev.flow.model import Operation as FlowOperation
from ki_dev.flow_ops.implement.machine import (
    IMPLEMENT,
    CheckpointRecorded,
    ControllerTask,
    RunStarted,
    RunState,
    WorkerInputsPrepared,
    decode_run_state,
    operation,
    operation_of,
)
from ki_dev.flow_ops.implement.record import RunData, encode_record
from ki_dev.flow_ops.implement.run_machine import Operation, Step
from ki_dev.flow_ops.implement.runtime_data import (
    _AGENT_ROLES,
    _log,
    _task,
)
from ki_dev.runner.events import ABLAUF, event_record, run_event_record
from ki_dev.runner.review_output import AgentProtocolError
from ki_dev.runner.safety import SafetyStop


class Drive:
    def _drive(self) -> None:
        """Schritte fahren, bis die Lauf-Maschine hält; nach jedem
        Schritt den Datensatz atomar ersetzen. Die Schrittgrenze folgt
        aus den Grenzen des Laufs (jede Rückkante zählt)."""
        run = decode_run_state(self._data["run_state"])
        maximum_steps = 20 + 12 * (
            run.limits.worker_attempts
            + run.limits.protocol_attempts
            + run.limits.process_retries
        )
        steps = 0
        while not self._lauf.halted:
            if steps == maximum_steps:
                raise RuntimeError(
                    f"Lauf {run.run_id} überschreitet die "
                    f"Schrittgrenze {maximum_steps}"
                )
            self._step()
            self._save()
            steps += 1

    def _save(self) -> None:
        """Erst die genommenen Kanten ins Ereignisprotokoll, dann den
        Datensatz: nach einem Absturz dazwischen schreibt die
        Wiederholung dieselben Zeilen nicht doppelt (``line``)."""
        run = decode_run_state(self._data["run_state"])
        for step in self._lauf.drain_steps():
            self._data["logged"] += 1
            self._log_step(run.run_id, step)
        self.store.save_record(encode_record(self._lauf, self._data))

    def _log_step(self, run_id: str, step: Step) -> None:
        transition = step.transition
        _log.info(
            "%s: %s --%s--> %s",
            step.region,
            transition.source,
            transition.event,
            transition.target,
        )
        ts = datetime.now(UTC).isoformat()
        line = self._data["logged"]
        self.store.append_event(
            event_record(
                line=line,
                seq=step.seq,
                ts=ts,
                flow=IMPLEMENT,
                run_id=run_id,
                transition=transition,
                target=transition.target,
                adapter=step.adapter,
            )
            if step.region == ABLAUF
            else run_event_record(
                line=line,
                seq=step.seq,
                ts=ts,
                run_id=run_id,
                region=step.region,
                transition=transition,
            )
        )

    def _apply(self, update: dict[str, object]) -> None:
        self._data.update(cast(RunData, update))

    def _step(self) -> None:
        """Einen Schritt fahren: eine offene Operation geht vor; sonst
        sagt der Ablauf, was zu tun ist (Moore-Ausgabe). Sofort
        erzeugte Ereignisse laufen direkt durch ``advance``, externe
        Wirkungen als Operation der Lauf-Maschine."""
        state = self._data
        pending = self._lauf.pending
        if pending is not None:
            self._apply(self._progress_operation(state, pending))
            return
        run = decode_run_state(state["run_state"])
        kind = operation(run.state, run.limits)
        if kind is None:
            raise RuntimeError(
                f"Ablauf hält in {run.state.phase.value}, der Lauf "
                "fährt aber"
            )
        if kind == "start":
            self._apply(self._transition(run, RunStarted()))
        elif kind == "task":
            self._apply(
                self._transition(run, ControllerTask(_task(state).task))
            )
        elif kind == "prepare":
            self._apply(self._prepare_worker(state, run))
        elif kind == "checkpoint":
            self._apply(self._transition(run, CheckpointRecorded()))
        else:
            self._lauf.send(
                "hold", operation=self._operation(state, run, kind)
            )

    def _prepare_worker(
        self, state: RunData, run: RunState
    ) -> dict[str, object]:
        if state["round_base"] is not None:
            return self._transition(run, WorkerInputsPrepared())
        try:
            base = self.evidence_collector.prepare(
                _task(state), state["round_id"]
            )
        except Exception as exc:
            return self._process_failure(
                state, f"{type(exc).__name__}: {exc}"
            )
        return {
            "round_base": base,
            "run_base": state["run_base"] or base,
        }

    def _operation(
        self, state: RunData, run: RunState, kind: str
    ) -> Operation:
        """Offene Operation mit stabiler Kennung: eine Wiederholung
        derselben Wirkung trifft ihr gespeichertes Ergebnis wieder."""
        repeatable = cast(
            FlowOperation, operation_of(run.state, run.limits)
        ).repeatable
        if repeatable:
            operation_id = f"final-{kind}-r{run.revision:04d}"
        elif kind == "review":
            operation_id = (
                f"r{state['round_id']:04d}-{kind}-"
                f"a{state['review_sequence']:04d}"
            )
        else:
            # Jeder relevante Zaehler muss einfliessen: ein
            # tatsaechlich neuer Bau-/Nachweisversuch kann
            # round_id und process_retry unveraendert lassen
            # (z. B. bei einer Protokoll-Wiederholung), wuerde
            # sonst dieselbe operation_id wie der vorige
            # Versuch erhalten und dessen gespeichertes
            # Artefakt faelschlich wiederverwenden. Ebenso jede
            # Entscheidung des Menschen: nach einer Worker-Eskalation
            # bleibt der Ablauf im selben Zustand, der Versuch mit
            # der Entscheidung ist aber neu.
            counters = run.state.counters
            operation_id = (
                f"r{state['round_id']:04d}-{kind}-"
                f"w{counters.worker_attempt:04d}"
                f"-p{counters.process_retry:04d}"
                f"-t{counters.protocol_attempt:04d}"
                f"-d{len(state['decisions']):04d}"
            )
        return {
            "id": operation_id,
            "kind": kind,
            "repeatable": repeatable,
        }

    def _progress_operation(
        self, state: RunData, pending: Operation
    ) -> dict[str, object]:
        """Zwei-Schreib-Protokoll: ein gespeichertes Ergebnis gilt;
        sonst Absicht speichern, Wirkung ausführen, Ergebnis
        speichern. Eine Absicht ohne Ergebnis nach Prozessende ist
        unklar, außer die Operation ist wiederholbar."""
        operation_id = cast(str, pending["id"])
        stored = self.store.load_artifact(operation_id)
        if stored is not None:
            self._lauf.send("artifact_saved")
            return self._accept_artifact(state, pending, stored)
        if self._lauf.started:
            self._lauf.send("interrupted")
            if self._lauf.halted:
                return {
                    "last_error": (
                        "Externe Wirkung wurde begonnen, aber kein "
                        f"Ergebnis wurde gesichert: {operation_id}"
                    )
                }
        else:
            stopped = self._begin(state, pending)
            if stopped is not None:
                return stopped
        return self._effect(state, cast(Operation, self._lauf.pending))

    def _begin(
        self, state: RunData, pending: Operation
    ) -> dict[str, object] | None:
        """Schutzwächter und Budget vor dem Aufruf; dann die Absicht
        speichern. Ein Schutzhalt liefert sein Update."""
        call_id = None
        if pending["kind"] in _AGENT_ROLES:
            actor = self._actor(pending)
            blocker = self._call_guards(
                _AGENT_ROLES[cast(str, pending["kind"])], actor
            )
            if blocker is not None:
                return self._safety_stop(state, blocker)
            if Measure.BUDGET in actor.spec.measures:
                call_id = f"{pending['id']}-{uuid.uuid4().hex}"
                try:
                    self._reserve(state, pending, actor, call_id)
                except SafetyStop as exc:
                    return self._safety_stop(state, str(exc))
        self._lauf.send("start", call_id=call_id)
        self._save()
        return None

    def _effect(
        self, state: RunData, pending: Operation
    ) -> dict[str, object]:
        """Externe Wirkung außerhalb der Maschinen; ihr Ausgang wird
        Ereignis."""
        try:
            value = self._metered_operation(state, pending)
        except AnswerPending as exc:
            # Halt des Ausführers, kein Ablaufzustand: die Operation
            # bleibt offen und läuft nach der Antwort des Boten erneut.
            self._lauf.send("answer_pending")
            return {"last_error": str(exc)}
        except (AgentTurnError, SafetyStop, PermissionError) as exc:
            return self._safety_stop(state, str(exc))
        except AgentProtocolError as exc:
            return self._protocol_failure(state, str(exc))
        except Exception as exc:
            return self._process_failure(
                state, f"{type(exc).__name__}: {exc}"
            )
        self.store.write_artifact(cast(str, pending["id"]), value)
        self._lauf.send("artifact_saved")
        return self._accept_artifact(state, pending, value)
