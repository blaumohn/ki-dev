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

from collections.abc import Mapping
from datetime import UTC, datetime

from ki_dev.flow.binding import BindingError, OperationFailure, validate
from ki_dev.flow.model import Flow, Transition
from ki_dev.fsm import Durable, bind
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.digest import _names, _walk, flow_digest
from ki_dev.runner.effects import Effects
from ki_dev.runner.events import MACHINE, event_record, run_event_record
from ki_dev.runner.handoff import (
    _ANSWER,
    Handoff,  # noqa: F401
    TurnRun,
    answered_by,
)
from ki_dev.runner.limits import (
    EMPTY_FLOW_SCHEMA,
    MEASUREMENT_SCHEMA,
    resolve,
)
from ki_dev.runner.package_store import _ARTIFACT, PackageStore
from ki_dev.runner.protocol import (
    RUN_DOC,
    AwaitingAnswer,
    ProcessError,
    ProtocolError,
    RunModel,
    TurnFailed,
    compose,
)


class PackageRunner(PackageStore):
    def __init__(
        self,
        flow: Flow,
        operations: BoundOperations,
        store: RunStore,
        *,
        max_steps: int = 1000,
        model: type[RunModel] = RunModel,
        turns: TurnRun | None = None,
        flow_limits: Mapping[str, object] | None = None,
        flow_limits_schema: Mapping[str, object] = EMPTY_FLOW_SCHEMA,
    ) -> None:
        """Standardwerte und Schema der Ablaufgrenzen."""
        validate(
            max_steps, {"type": "integer", "minimum": 1}, "max_steps"
        )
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
        self.turns = turns
        self.effects = Effects(operations, turns)
        self.max_steps = max_steps
        self.model_type = model
        self.flow_limits = dict(flow_limits or {})
        self.flow_limits_schema = flow_limits_schema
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
    ) -> dict:
        """Neuer Lauf; ``again`` beginnt ausdrücklich neu."""
        limits = resolve(
            limits or {},
            self.roles,
            self.flow_limits,
            self.flow_limits_schema,
        )
        with self.store.acquire_writer():
            previous = self.store.load_record()
            if previous is not None and not again:
                raise RunStoreError(
                    f"Lauf {self.store.run_id} existiert bereits unter "
                    f"{self.store.root}; status und resume zeigen und "
                    "setzen ihn fort, eine andere Lauf-ID beginnt neu"
                )
            self.path = []
            self.data = dict(data)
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
                    {"package": self.flow.name, "digest": self.digest}
                )
            else:
                self.line = int(previous.get("line", 0))
                self.attempts = int(previous.get("attempts", 0))
                self._restart()
                self._jump(previous)
            self._save()
            return self._drive()
    def resume(self) -> dict:
        with self.store.acquire_writer():
            self._load()
            self.path = []
            if self.status in {"running", "awaiting_input", "stopped"}:
                self._send("resume")
                self._save()
            return self._drive()

    def answer(self) -> dict:
        """Ein Mensch gibt den interaktiven Halt zur Fortsetzung frei.

        Was die Antwort im Ablauf bewirkt, bestimmt dessen Kante.
        """
        with self.store.acquire_writer():
            self._load()
            self.path = []
            if self.status not in {"paused_interactive", "waiting"}:
                raise RunStoreError(
                    "Lauf wartet nicht auf eine menschliche Freigabe"
                )
            self._send("answer")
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
            self.effects.reconcile_call(pending, artifact)
            self._accept(pending, artifact)
            self.store.write_artifact(
                pending["id"], {"result": artifact}
            )
            self._send("reconcile")
            self._save()
            return self._drive()

    @property
    def status(self) -> str:
        states = RUN_DOC["states"]["lauf"]["states"]["halt"]["states"]
        return next(
            s for s in self.machine.configuration if s in states
        )

    @property
    def state(self) -> str:
        return next(
            s
            for s in self.machine.configuration
            if s in self.flow.states
        )

    def _drive(self) -> dict:
        while self.status == "running":
            if self.revision >= self.max_steps:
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
                self._send("turn_failed", reason=str(exc))
                return
            except OperationFailure as exc:
                if operation.failure is None:
                    self._send("failed", error=exc)
                    return
                artifact = {"failure": operation.failure}
                self.store.write_artifact(
                    pending["id"], {"failed": artifact}
                )
                self._failure(operation.failure)
                return
            except BindingError:
                raise
            except (OSError, ValueError, RunStoreError) as exc:
                self._send("failed", error=exc)
                return
            self.store.write_artifact(
                pending["id"], {"result": artifact}
            )
        else:
            validate(artifact, _ARTIFACT, "artifact")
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
        self.data.update(update)
        by = (
            MACHINE
            if pending["kind"] in self.operations.bindings
            else answered_by(artifact)
        )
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

    def _send(
        self, event: str, by: str = MACHINE, **kwargs: object
    ) -> None:
        """Ereignis an die Lauf-Maschine; jede genommene Kante wird
        protokolliert, die des Ablaufs mit ``by`` (wer das Ereignis
        brachte)."""
        source = self.state
        if event == "measured":
            validate(
                kwargs.get("measurement"), MEASUREMENT_SCHEMA, event
            )
        self.machine.send(event, **kwargs)
        if self.status == "running":
            self.model.halt_reason = None
        for taken in self.machine.journal:
            region = self.regions[taken.owner]
            key = (taken.owner, taken.index, source)
            if region == "ablauf" and key not in self.flow.edges:
                continue  # raise-Empfänger ohne eigene Ablaufkante
            self.line += 1
            common = {
                "line": self.line,
                "ts": datetime.now(UTC).isoformat(),
                "run_id": self.store.run_id,
            }
            if region == "ablauf":
                self.revision += 1
                self.path.append(self.flow.edges[key])
                row = event_record(
                    **common,
                    seq=self.revision,
                    flow=self.flow,
                    transition=self.flow.edges[key],
                    target=self.state,
                    adapter=by,
                )
            else:
                item = self.items[(taken.owner, taken.index)]
                row = run_event_record(
                    **common,
                    seq=self.revision,
                    region=region,
                    transition=Transition(
                        taken.owner,
                        taken.event,
                        taken.target,
                        cond=(
                            *_names(item.get("cond")),
                            *(
                                "!" + n
                                for n in _names(item.get("unless"))
                            ),
                        ),
                        actions=tuple(_names(item.get("on"))),
                    ),
                )
            self.store.append_event(row)
        self.machine.journal.clear()


