"""Der Ausführer: fährt einen Ablauf als Region der Lauf-Maschine.

Alle Regionen benutzen dieselbe Statechart-Bibliothek und run.toml.
Der Runner kennt Bindungen, JSON-Nutzdaten und Ereignisse. Gebundene
Katalogoperationen führt BoundOperations aus; Übergaben ohne Bindung
bearbeitet TurnRun (etwa Dispatch). AwaitingAnswer hält den Lauf in
``awaiting_input``; ``resume`` führt die Übergabe erneut aus.

Beide laufen im Zwei-Schreib-Protokoll der Region ``operation``:
Absicht speichern, Wirkung, Ergebnis speichern, dann das Ereignis.
Wächter und Aktionen setzt das RunModel des Pakets um.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext

from ki_dev.flow.binding import BindingError, OperationFailure, validate
from ki_dev.flow.model import Flow, Transition
from ki_dev.flow.run_data import apply_turn_update
from ki_dev.fsm import Durable, bind
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.digest import _walk, flow_digest
from ki_dev.runner.effects import Effects
from ki_dev.runner.events import MACHINE
from ki_dev.runner.handoff import (
    _ANSWER,
    Handoff,  # noqa: F401
    TurnRun,
    answered_by,
)
from ki_dev.runner.limits import resolve
from ki_dev.runner.package_store import PackageStore
from ki_dev.runner.pre_turn import turn_blocker
from ki_dev.runner.protocol import (
    RUN_DOC,
    AwaitingAnswer,
    ProcessError,
    ProtocolError,
    RunModel,
    TurnFailed,
    compose,
)
from ki_dev.runner.record_contract import ARTIFACT_SCHEMA
from ki_dev.runner.session_handoff import RESUMABLE

Prepare = Callable[["PackageRunner"], None] | None
"""Vorbereitung unter der Schreibsperre, vor dem ersten Ereignis."""


class PackageRunner(PackageStore):
    def __init__(
        self,
        flow: Flow,
        operations: BoundOperations,
        store: RunStore,
        *,
        resources: Callable[[], AbstractContextManager] = nullcontext,
        model: type[RunModel] = RunModel,
        turns: TurnRun | None = None,
        flow_limits: Mapping[str, object] | None = None,
        flow_limits_schema: Mapping[str, object] | None = None,
        input_errors: tuple[type[Exception], ...] = (),
    ) -> None:
        """Ablaufgrenzen aus dem Modell, explizit überschreibbar.

        ``input_errors`` reicht Aufruffehler unverändert weiter.
        """
        used = {
            op.do for s in flow.states.values() for op in s.operations
        }
        bound = used & set(flow.bindings)
        if bound != set(operations.bindings):
            raise RunStoreError(
                "Paket und Bindungen haben anderes Vokabular"
            )
        if dict(flow.bindings) != dict(operations.bindings):
            raise RunStoreError("Bindungen weichen vom Paket ab")
        if used - bound and turns is None:
            raise RunStoreError(
                "Übergaben ohne Bearbeiter: "
                + ", ".join(sorted(used - bound))
            )
        self.flow, self.operations, self.store = flow, operations, store
        # Ein Ablauf ohne [[phase]] (eigenes [statechart]): eine Phase.
        self.phases = max(1, len(flow.phases))
        self.resources = resources
        self.turns = turns
        self.effects = Effects(
            operations, turns, flow, lambda: self.model
        )
        self.model_type = model
        self.input_errors = input_errors
        self.flow_limits = dict(
            model.flow_limits if flow_limits is None else flow_limits
        )
        self.flow_limits_schema = (
            model.flow_limits_schema
            if flow_limits_schema is None
            else flow_limits_schema
        )
        self.roles = {
            op.role
            for s in flow.states.values()
            for op in s.operations
            if op.role is not None
        }
        self.chart = bind(
            compose(RUN_DOC, flow.statechart),
            model,
            also=frozenset(
                g.removeprefix("!")
                for s in flow.states.values()
                for op in s.operations
                for g in op.cond
            )
            | set(flow.vocabulary.guards)
            | set(flow.vocabulary.actions),
        )
        self.regions = {}
        self.items = {}
        for region, state in self.chart.doc["states"]["lauf"][
            "states"
        ].items():
            for sid, item in _walk({region: state}):
                self.regions[sid] = region
                for index, transition in enumerate(
                    item.get("transitions", ())
                ):
                    self.items[(sid, index)] = transition
        self.digest = flow_digest(flow)
        self.path: list[Transition] = []

    def start(
        self,
        data: dict,
        at: str | None = None,
        *,
        again: bool = False,
        limits: Mapping[str, object] | None = None,
        manifest_extra: Mapping[str, object] | None = None,
    ) -> dict:
        """Neuer Lauf; ``again`` beginnt ausdrücklich neu."""
        limits = resolve(
            limits or {}, self.roles, self.flow_limits,
            self.flow_limits_schema, phases=self.phases,
        )
        with self.store.acquire_writer():
            if not again:
                require_new(self.store)
            previous = self.store.load_record()
            self.path = []
            self.data = dict(data)
            self.operations.prepare(self.data)
            self.model = self.model_type(data=self.data, limits=limits)
            self.machine = Durable(
                self.chart,
                self.model,
                None if at is None else self._at(at),
            )
            self.revision = 0
            self.line = 0
            self.attempts = 0
            if previous is None:
                self.store.initialize(
                    {**(manifest_extra or {}),
                     "package": self.flow.name, "digest": self.digest}
                )
            else:
                self.line = int(previous.get("line", 0))
                self.attempts = int(previous.get("attempts", 0))
                self._restart()
                self._jump(previous)
            self._save()
            return self._drive()

    def resume(self, *, prepare: Prepare = None) -> dict:
        """Fortsetzen; Vorbereitung unter der Schreibsperre."""
        with self.store.acquire_writer():
            self._load()
            self.path = []
            if prepare is not None:
                prepare(self)
            if self.status in RESUMABLE:
                self._send("resume")
                self._save()
            return self._drive()

    def answer(self, *, prepare: Prepare = None) -> dict:
        """Ein Mensch gibt den interaktiven Halt zur Fortsetzung frei.

        Was die Antwort im Ablauf bewirkt, bestimmt dessen Kante.
        """
        return self._release(
            {"paused_interactive", "waiting"}, prepare,
            "Lauf wartet nicht auf eine menschliche Freigabe",
        )

    def retry(self, *, prepare: Prepare = None) -> dict:
        """Neuversuch im Halt ``start_failed``; ``prepare`` prüft den
        Nachweis unter der Schreibsperre erneut."""
        return self._release(
            {"start_failed"}, prepare,
            "Lauf wartet nicht auf einen Neuversuch",
        )

    def _release(
        self, halts: set[str], prepare: Prepare, refusal: str,
    ) -> dict:
        with self.store.acquire_writer():
            self._load()
            self.path = []
            if self.status not in halts:
                raise RunStoreError(refusal)
            if prepare is not None:
                prepare(self)
            # Eine offene Operation freigeben, ohne dem Ablauf eine
            # fachliche Antwort zu senden.
            event = (
                "retry_authorized" if self.model.pending else "answer"
            )
            self._send(event)
            self._save()
            return self._drive()

    def reconcile(self, artifact: object) -> dict:
        with self.store.acquire_writer():
            self._load()
            self.path = []
            if self.status != "uncertain" or self.model.pending is None:
                raise RunStoreError(
                    "Lauf wartet nicht auf einen Abgleich"
                )
            pending = self.model.pending
            self._accept(pending, artifact)
            self.effects.reconcile_call(pending, artifact)
            self.store.write_artifact(
                pending["id"], {"result": artifact}
            )
            self._send("reconcile")
            self._save()
            return self._drive()

    def abandon(self, proceed: Callable[[PackageRunner], dict]) -> dict:
        """Unter der Schreibsperre fortsetzen (:mod:`.abandon`)."""
        with self.store.acquire_writer():
            self._load()
            self.path = []
            return proceed(self)

    def _drive(self) -> dict:
        with self.resources():
            return self._drive_scoped()

    def _drive_scoped(self) -> dict:
        while self.status == "running":
            if self.revision >= self.model.limits["run"]["max_steps"]:
                raise RunStoreError("Technische Schrittgrenze erreicht")
            self._step()
            self._save()
        self._write_halt_note()
        pending = self.model.pending
        return {
            "status": self.status,
            "state": self.state,
            "data": self.data,
            "path": list(self.path),
            "attempt": None if pending is None else pending["attempt"],
            "reason": self._halt_reason(),
        }

    def _step(self) -> None:
        operation = self.flow.operation(
            self.state, lambda name: bool(getattr(self.model, name)())
        )
        if operation is None:
            raise RunStoreError("Aktiver Zustand hat keine Operation")
        if self.model.pending is None:
            attempt = None
            if operation.do in self.operations.bindings:
                self.operations.inputs(operation.do, self.data)
            else:
                self.attempts += 1
                attempt = f"{self.store.run_id}:{self.attempts}"
            self._send(
                "hold",
                operation={
                    # Auch bei again bleibt die Kennung eindeutig.
                    "id": f"op-{self.line + 1:08d}",
                    "kind": operation.do,
                    "repeatable": operation.repeatable,
                    "attempt": attempt,
                },
            )
            return
        pending = dict(self.model.pending)
        if pending["kind"] != operation.do:
            raise RunStoreError(
                "Offene Operation passt nicht zum Zustand"
            )
        artifact = self.store.load_artifact(pending["id"])
        if artifact is None:
            try:
                if "started" in self.machine.configuration:
                    self._send("interrupted")
                    if self.status != "running":
                        return
                else:
                    measurement = self.effects.measure(
                        pending, self.state, self.data, self.path
                    )
                    if measurement is not None:
                        self._send("measured", measurement=measurement)
                        if self.status != "running":
                            return
                    self.effects.turn_starting(
                        pending, self.state, self.data, self.path
                    )
                    call_id = self.effects.reserve(
                        pending, self.state, self.data, self.path
                    )
                    self._send("start", call_id=call_id)
                    self._save()
                    pending = dict(self.model.pending)
                artifact = self.effects.execute(
                    pending, self.state, self.data, self.path
                )
            except AwaitingAnswer:
                self._send("answer_pending")
                return
            except (ProcessError, ProtocolError) as exc:
                self._send(exc.event, error=exc)
                return
            except TurnFailed as exc:
                self._send(exc.event, reason=str(exc), not_started=(
                    exc.event == "agent_failed"
                    and turn_blocker(self.store, pending) is None
                ))
                return
            except OperationFailure as exc:
                if operation.failure is None:
                    self._send("failed", error=exc)
                    return
                artifact = {
                    "failure": operation.failure,
                    "detail": f"{type(exc).__name__}: {exc}",
                }
                self.store.write_artifact(
                    pending["id"], {"failed": artifact}
                )
                self._failure(operation.failure)
                return
            except (*self.input_errors, BindingError):
                raise
            except (OSError, ValueError, RunStoreError) as exc:
                self._send("failed", error=exc)
                return
            self.store.write_artifact(
                pending["id"], {"result": artifact}
            )
        else:
            validate(artifact, ARTIFACT_SCHEMA, "artifact")
            if "failed" in artifact:
                if artifact["failed"]["failure"] != operation.failure:
                    raise RunStoreError(
                        "Fehlerereignis passt nicht zum Paket"
                    )
                self._failure(operation.failure)
                return
            artifact = artifact["result"]
        update, event = self._accept(pending, artifact)
        self._send("artifact_saved")
        bound = pending["kind"] in self.operations.bindings
        apply_turn_update(self.data, update, keep_none=bound)
        by = MACHINE if bound else answered_by(artifact)
        # Wie recorded_turn_path: Die Antwort begrenzt frühere Kanten;
        # ihre eigene Kantenübergabe gilt für den nächsten Turn.
        if by != MACHINE:
            self.path = []
        self._send(event, by=by, payload=artifact)

    def _accept(
        self, pending: Mapping[str, object], artifact: object
    ) -> tuple[dict, str]:
        kind = str(pending["kind"])
        if kind in self.operations.bindings:
            return self.operations.accept(kind, artifact)
        validate(artifact, _ANSWER, f"{kind}.answer")
        answer = dict(artifact)  # type: ignore[call-overload]
        return dict(answer["update"]), str(answer["event"])

    def _failure(self, event: str) -> None:
        self._send("failed")
        self._send(event)


def require_new(store: RunStore) -> None:
    """Einen Datensatz unter der Lauf-ID ablehnen."""
    if store.load_record() is not None:
        raise RunStoreError(
            f"Lauf {store.run_id} existiert bereits unter "
            f"{store.root}; status und resume zeigen und "
            "setzen ihn fort, eine andere Lauf-ID beginnt neu"
        )
