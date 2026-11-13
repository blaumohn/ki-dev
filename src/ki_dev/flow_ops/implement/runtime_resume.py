"""Teil der Implementierungslaufzeit: Resume."""

from __future__ import annotations

from dataclasses import replace
from typing import cast

from ki_dev.adapter.contract import BeadsChange, RunTask
from ki_dev.flow_ops.implement.decisions import (
    changes_task,
    decision_document,
)
from ki_dev.flow_ops.implement.machine import (
    DecisionTaken,
    InvalidTransition,
    ResumeRequested,
    decode_run_state,
    encode_run_state,
)
from ki_dev.flow_ops.implement.run_machine import Operation
from ki_dev.flow_ops.implement.runtime_data import (
    RunResult,
    RunResumeError,
    _encode_task,
    _read_record,
    _result,
    _task,
)
from ki_dev.fsm import TransitionNotAllowed
from ki_dev.runner.events import MACHINE
from ki_dev.runner.safety import SafetyStop


class Resume:
    def resume(
        self,
        answer: str | None = None,
        task: RunTask | None = None,
        accept_beads: str | None = None,
    ) -> RunResult:
        """Lauf fortsetzen: ohne Entscheidung (``resume``: nach
        Prozessende, nach abgelegter Antwort des Boten) oder mit
        Entscheidung des Menschen (wartende Entscheidung, Pause). Eine
        Entscheidung ist eine Antwort, ein geänderter Auftrag ``task``
        (Bead neu gelesen) oder beides. Was zum Status nicht passt,
        weist die Lauf-Maschine ab. Ein geänderter Beads-Stand ohne
        Bestätigung ``accept_beads`` weist ab, bevor sich etwas bewegt
        (siehe :meth:`_confirmed_beads`)."""
        self._load()
        if answer is not None and not answer.strip():
            raise RunResumeError("Antwort darf nicht leer sein")
        document = decision_document(
            _task(self._data),
            task or _task(self._data),
            answer,
            self._data["round_id"],
        )
        decided = answer is not None or changes_task(document)
        if not decided:
            self._refuse_without_decision()
        confirmed = self._confirmed_beads(accept_beads)
        if not decided:
            self._send_resume("resume", "Fortsetzen ohne Antwort")
            self._data["last_error"] = None
        elif answer is None and "answer" not in self._lauf.allowed:
            # Bead geändert, der Lauf wartet aber nicht auf den
            # Menschen (etwa nach Prozessende): fortsetzen, die
            # Änderung gilt ab dem nächsten Turn.
            self._send_resume("resume", "Fortsetzen")
            self._data["last_error"] = None
        else:
            self._send_resume("answer", "Eine Antwort")
            self._answer()
        if decided:
            self._decide(document, task)
        if confirmed is not None:
            self._adopt_beads(confirmed)
        self._drive()
        return self.result()

    def _refuse_without_decision(self) -> None:
        """Ein Halt für den Menschen geht nur mit Entscheidung weiter;
        ohne sie stünde dieselbe Frage erneut an."""
        if "resume" not in self._lauf.allowed and (
            "answer" in self._lauf.allowed
        ):
            raise RunResumeError(
                "Der Lauf wartet auf eine Entscheidung: Auftrag im "
                "Bead ändern und/oder eine Antwort geben "
                "(resume --answer)"
            )

    def _send_resume(self, event: str, what: str) -> None:
        try:
            self._lauf.send(event)
        except TransitionNotAllowed:
            raise RunResumeError(
                f"{what} passt nicht zum Laufstatus "
                f"{self._lauf.status} (möglich: "
                f"{', '.join(self._lauf.allowed) or '-'})"
            ) from None

    def _answer(self) -> None:
        """Entscheidung des Menschen: nach einer Pause geht es im
        Quellzustand weiter, der Ablauf bewegt sich nicht; eine
        wartende Entscheidung setzt der Ablauf fort (zum Controller)."""
        run = decode_run_state(self._data["run_state"])
        if run.escalation is not None:
            update = {
                "run_state": encode_run_state(
                    replace(run, escalation=None)
                )
            }
        else:
            try:
                update = self._transition(run, ResumeRequested())
            except InvalidTransition as exc:
                raise RunResumeError(
                    f"Antwort passt nicht zu {run.state.phase.value}"
                ) from exc
        self._apply({**update, "decision": None, "last_error": None})

    def _decide(
        self, document: dict[str, object], task: RunTask | None
    ) -> None:
        """Entscheidung festhalten; ein geänderter Auftrag ersetzt die
        Kopie im Lauf, damit Prompts und Bindung von ``fix`` ihm
        folgen."""
        update: dict[str, object] = {
            "decisions": [*self._data["decisions"], document]
        }
        if task is not None and changes_task(document):
            update["task"] = _encode_task(task)
        # Der Mensch hat die Ursache geklärt: Korrekturrunden des
        # Ablaufs beginnen neu, auch nach leeren Versuchen vor dem
        # Halt.
        run = decode_run_state(self._data["run_state"])
        update |= self._transition(
            run, DecisionTaken(), adapter=MACHINE
        )
        self._apply(update)

    def _confirmed_beads(
        self, accepted: str | None
    ) -> BeadsChange | None:
        """Beads-Stand gegen die Laufbasis prüfen. Eine Abweichung
        übernimmt nur, wer genau diesen Stand gesehen und bestätigt
        hat; sonst startet kein Agent. Git läuft weiter durch Checks und
        Review. Ein Lauf ohne offene Fortsetzung bleibt der
        Lauf-Maschine überlassen."""
        state = self._data
        if state["run_base"] is None or not (
            {"resume", "answer", "reconcile"} & set(self._lauf.allowed)
        ):
            return None
        try:
            change = self.evidence_collector.beads_change(
                _task(state), state["run_base"]
            )
        except Exception as exc:
            raise RunResumeError(
                f"Beads-Stand nicht prüfbar: {exc}"
            ) from exc
        if change is None or accepted == change.result:
            return change
        raise RunResumeError(
            f"Beads geändert seit der Laufbasis:\n{change.summary}\n"
            f"Übernehmen mit: --accept-beads {change.result}"
        )

    def _adopt_beads(self, change: BeadsChange) -> None:
        """Alle Beads-Grenzen rücken auf den bestätigten Stand. Die
        Bestätigung bleibt samt Diff im Lauf, denn die alte Basis ist
        danach überschrieben."""
        state = self._data
        beads = {"medium": "beads", "value": change.result}
        self.store.write_handoff(
            f"beads-accepted-{change.result}",
            {
                "base": change.base,
                "result": change.result,
                "summary": change.summary,
            },
        )
        self._apply(
            {
                name: {
                    **cast(dict[str, object], state[name]),
                    "beads": beads,
                }
                for name in ("run_base", "round_base", "reviewed_refs")
                if state[name] is not None
            }
        )

    def reconcile(
        self,
        operation_id: str,
        artifact: object,
        accept_beads: str | None = None,
    ) -> RunResult:
        """Uebernimm ein extern abgeglichenes Ergebnis explizit."""
        self._load()
        confirmed = self._confirmed_beads(accept_beads)
        try:
            self._lauf.send("reconcile")
        except TransitionNotAllowed:
            raise RunResumeError(
                "Lauf hat keine unklare Operation"
            ) from None
        pending = cast(Operation, self._lauf.pending)
        if pending["id"] != operation_id:
            raise RunResumeError(
                "Abgleich gehoert nicht zur unklaren Operation"
            )
        if pending["call_id"]:
            try:
                self._ledger.reconcile(
                    cast(str, pending["call_id"]), artifact
                )
            except SafetyStop as exc:
                raise RunResumeError(str(exc)) from exc
        self.store.write_artifact(operation_id, artifact)
        self._data["last_error"] = None
        if confirmed is not None:
            self._adopt_beads(confirmed)
        self._drive()
        return self.result()

    def result(self) -> RunResult:
        if self._data is None:
            self._load()
        return _result(self._lauf, self._data)

    def _load(self) -> None:
        self._lauf, self._data = _read_record(self.store)
