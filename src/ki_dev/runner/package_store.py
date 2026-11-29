"""Persistenz und Halt-Notizen des Paket-Ausführers."""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import cast

from ki_dev.flow.binding import validate
from ki_dev.flow.model import Transition
from ki_dev.fsm import Durable, configuration_of
from ki_dev.run_store import RunStoreError
from ki_dev.runner.digest import _names
from ki_dev.runner.events import (
    LAUF,
    MACHINE,
    RESTART,
    event_record,
    run_event_record,
    validate_record,
)
from ki_dev.runner.limits import COUNT, MEASUREMENT_SCHEMA
from ki_dev.runner.protocol import ProtocolError
from ki_dev.runner.session_handoff import (
    answer_effects,
    answers_in_halt,
    build_handoff,
    escalation_answer_schema,
)

JUMP = "@jump"
"""Ereignis der Protokollzeile eines Neubeginns an anderer Stelle."""


class PackageStore:
    """Persistenzmethoden für den Zustand von PackageRunner."""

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
            error = kwargs.get("error")
            if taken.event == "protocol_error" and isinstance(
                error, ProtocolError
            ):
                row.update(
                    reason=str(error), answer_path=error.answer_path
                )
                validate_record(row)
            self.store.append_event(row)
        self.machine.journal.clear()

    def _at(self, state: str) -> dict:
        """Datensatz einer frischen Maschine, deren Ablauf in
        ``state`` steht (Start an einem Zustand)."""
        self.flow.state(state)
        fresh = Durable(self.chart, self.model_type())
        rest = [
            s
            for s in fresh.configuration
            if self.regions.get(s) != "ablauf"
        ]
        chain = configuration_of(self.chart, state)
        ablauf = chain[chain.index("ablauf") :]
        configuration = []
        for item in (*rest[:1], *ablauf, *rest[1:]):
            if item not in configuration:
                configuration.append(item)
        return {"state": configuration, "history": {}}

    def _restart(self) -> None:
        """Ein neuer Lauf im selben Protokoll: die Regionen des Laufs
        beginnen wieder im Anfangszustand (Zeile
        ``lauf --@start--> lauf``)."""
        self.line += 1
        self.store.append_event(
            run_event_record(
                line=self.line,
                seq=self.revision,
                ts=datetime.now(UTC).isoformat(),
                run_id=self.store.run_id,
                region=LAUF,
                transition=Transition(LAUF, RESTART, LAUF),
            )
        )

    def _jump(self, previous: Mapping[str, object]) -> None:
        """Beginnt ein neuer Lauf desselben Ablaufs woanders, als der
        letzte hielt, steht ``letzter Halt --@jump--> Start`` im
        Protokoll; ``check_conformance`` meldet es als Abweichung."""
        if (
            previous.get("flow") != self.flow.name
            or "machine" not in previous
        ):
            return
        machine = cast(Mapping[str, list[str]], previous["machine"])
        last = next(
            (s for s in machine["state"] if s in self.flow.states),
            None,
        )
        if last is None or last == self.state:
            return
        self.line += 1
        self.store.append_event(
            event_record(
                line=self.line,
                seq=self.revision,
                ts=datetime.now(UTC).isoformat(),
                flow=self.flow,
                run_id=self.store.run_id,
                transition=Transition(last, JUMP, self.state),
                target=self.state,
                adapter=MACHINE,
            )
        )

    def _save(self) -> None:
        self.store.save_record(
            {
                "flow": self.flow.name,
                "status": self.status,
                "state": (
                    self.path[-1].target
                    if self.status == "finished" and self.path
                    else self.state
                ),
                "digest": self.digest,
                "machine": self.machine.record,
                "pending": self.model.pending,
                "data": self.data,
                "limits": self.model.limits,
                "halt_reason": self.model.halt_reason,
                "revision": self.revision,
                "line": self.line,
                "attempts": self.attempts,
            }
        )

    def _load(self) -> None:
        record = self.store.load_record()
        validate(record, _RECORD, "record")
        if record["digest"] != self.digest:
            raise RunStoreError("Paket wurde seit Laufbeginn verändert")
        self.data = record["data"]
        self.model = self.model_type(
            record["pending"], self.data, _record_limits(record)
        )
        self.model.halt_reason = record["halt_reason"]
        self.machine = Durable(
            self.chart, self.model, record["machine"]
        )
        self.revision = record["revision"]
        self.line = record["line"]
        self.attempts = record["attempts"]

    def _write_halt_note(self) -> None:
        pending = self.model.pending
        if self.status != "finished":
            handoff_id = f"rev{self.revision:06d}-{self.status}"
            path = self.store.run_dir / "handoffs"
            if not (path / f"{handoff_id}.json").exists():
                reason = self._halt_reason()
                note = build_handoff(
                    self.store,
                    flow=self.flow.name,
                    state=self.state,
                    status=self.status,
                    reason=reason,
                    pending=None if pending is None else pending["id"],
                    data=self.data,
                )
                schema = escalation_answer_schema(
                    self.flow, self.state, self.status, reason, pending,
                )
                if schema is None and answers_in_halt(
                    self.flow, self.state, self.status
                ):
                    schemas = getattr(self.turns, "output_schemas", {})
                    schema = schemas.get(self.state)
                if schema is not None:
                    note["output_schema"] = schema
                    effects = answer_effects(
                        self.flow, self.state, schema, self.model,
                        self.data.get("bead_id"),
                    )
                    if effects:
                        note["answer_effects"] = effects
                self.store.write_handoff(
                    handoff_id,
                    note,
                    directory="handoffs",
                )

    def _halt_reason(self) -> str | None:
        if self.model.halt_reason is not None:
            return self.model.halt_reason
        if self.status == "waiting":
            return self.state
        if self.status == "paused_interactive":
            return next(
                str(row["event"])
                for row in reversed(self.store.load_events())
                if row["region"] == "halt"
                and row["target"] == self.status
            )
        return None


def _record_limits(record: dict) -> dict:
    """Bei Altläufen die Schrittgrenze aus dem Datensatz übernehmen."""
    limits = record["limits"]
    run = limits.get("run")
    if (
        isinstance(run, dict)
        and "max_steps" in record and "max_steps" not in run
    ):
        run = {**run, "max_steps": record["max_steps"]}
    validate(
        run,
        {
            "type": "object",
            "required": ["max_steps"],
            "properties": {"max_steps": COUNT},
        },
        "record.limits.run", property_paths=True,
    )
    return {**limits, "run": run}


_RECORD = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "flow",
        "digest",
        "machine",
        "pending",
        "data",
        "limits",
        "halt_reason",
        "revision",
        "line",
        "attempts",
    ],
    "properties": {
        "flow": {"type": "string"},
        "status": {"type": "string"},
        "state": {"type": "string"},
        "digest": {"type": "string"},
        "machine": {"type": "object"},
        "data": {"type": "object"},
        "limits": {"type": "object"},
        "halt_reason": {
            "anyOf": [{"type": "null"}, {"type": "string"}]
        },
        "pending": {
            "anyOf": [
                {"type": "null"},
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "id",
                        "kind",
                        "repeatable",
                        "attempt",
                        "call_id",
                        "process_retry",
                        "protocol_attempt",
                    ],
                    "properties": {
                        "process_retry": {
                            "type": "integer", "minimum": 0,
                        },
                        "protocol_attempt": {
                            "type": "integer", "minimum": 0,
                        },
                        "id": {
                            "type": "string",
                            "pattern": r"^op-[0-9]{8,}$",
                        },
                        "kind": {"type": "string"},
                        "repeatable": {"type": "boolean"},
                        "attempt": {
                            "anyOf": [
                                {"type": "null"},
                                {"type": "string"},
                            ]
                        },
                        "call_id": {
                            "anyOf": [
                                {"type": "null"},
                                {"type": "string", "minLength": 1},
                            ]
                        },
                    },
                },
            ]
        },
        "revision": {"type": "integer", "minimum": 0},
        "line": {"type": "integer", "minimum": 0},
        "attempts": {"type": "integer", "minimum": 0},
        "max_steps": COUNT,  # Ablageformat der Altläufe
    },
}


_ARTIFACT = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "result": {},
        "failed": {
            "type": "object",
            "required": ["failure"],
            "additionalProperties": False,
            "properties": {
                "failure": {"type": "string"},
                "detail": {"type": "string"},
            },
        },
    },
    "oneOf": [{"required": ["result"]}, {"required": ["failed"]}],
}
