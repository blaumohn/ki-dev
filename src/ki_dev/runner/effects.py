"""Wirkungen offener Operationen außerhalb der Lauf-Maschine."""

from collections.abc import Callable, Mapping, Sequence

from ki_dev.flow.model import Flow, Transition
from ki_dev.run_store import RunStoreError
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.handoff import Handoff, TurnRun
from ki_dev.runner.protocol import RunModel
from ki_dev.runner.session_handoff import held_guards, renewed_keys


class Effects:
    def __init__(
        self, operations: BoundOperations, turns: TurnRun | None,
        flow: Flow, model: Callable[[], RunModel],
    ) -> None:
        """``model`` liefert das Laufmodell zum Zeitpunkt der Übergabe:
        seine geltenden Wächter und erneuerten Sitzungen."""
        self.operations = operations
        self.turns = turns
        self.flow = flow
        self.model = model

    def execute(
        self,
        pending: Mapping[str, object],
        state: str,
        data: Mapping[str, object],
        path: Sequence[Transition],
    ) -> object:
        kind = str(pending["kind"])
        if kind in self.operations.bindings:
            return self.operations.execute(kind, data)
        assert self.turns is not None
        handoff = self.handoff(pending, state, data, path)
        return dict(self.turns(handoff))

    def handoff(
        self,
        pending: Mapping[str, object],
        state: str,
        data: Mapping[str, object],
        path: Sequence[Transition],
    ) -> Handoff:
        return Handoff(
            state,
            str(pending["attempt"]),
            dict(data),
            tuple(path),
            operation=str(pending["id"]),
            call_id=pending.get("call_id"),  # type: ignore[arg-type]
            guards=held_guards(self.flow, self.model()),
            renewals=renewed_keys(self.model()),
        )

    def turn_starting(
        self,
        pending: Mapping[str, object],
        state: str,
        data: Mapping[str, object],
        path: Sequence[Transition],
    ) -> None:
        """Arbeitsbaum-Basis vor ``start`` (Wirkung, nur Übergaben);
        ein Erfassungsfehler verhindert den Start."""
        starting = getattr(self.turns, "turn_starting", None)
        bound = pending["kind"] in self.operations.bindings
        if bound or starting is None:
            return
        starting(self.handoff(pending, state, data, path))

    def reserve(
        self,
        pending: Mapping[str, object],
        state: str,
        data: Mapping[str, object],
        path: Sequence[Transition],
    ) -> str | None:
        """Budgetreservierung vor ``start`` (Wirkung, nie in der SM):
        ``None``, wenn der Executor nicht im Budget gebucht wird."""
        reserve = getattr(self.turns, "reserve", None)
        bound = pending["kind"] in self.operations.bindings
        if bound or reserve is None:
            return None
        return reserve(self.handoff(pending, state, data, path))

    def reconcile_call(
        self, pending: Mapping[str, object], artifact: object
    ) -> None:
        """Eine offene Budgetreservierung gleicht der Nachweis ab
        (Wirkung); ohne Reservierung nichts zu tun."""
        call_id = pending.get("call_id")
        if call_id is None:
            return
        reconcile = getattr(self.turns, "reconcile", None)
        if reconcile is None:
            raise RunStoreError("Abgleich ohne Verbrauchsbilanz")
        reconcile(str(call_id), artifact)

    def abandon_call(
        self, pending: Mapping[str, object], bound_usd: float | None
    ) -> None:
        """Eine abgebrochene Reservierung mit der Obergrenze verbuchen
        (Wirkung); ohne Reservierung nichts zu tun."""
        call_id = pending.get("call_id")
        if call_id is None:
            return
        abandon = getattr(self.turns, "abandon", None)
        if abandon is None:
            raise RunStoreError("Abbruch ohne Verbrauchsbilanz")
        abandon(str(call_id), bound_usd)

    def measure(
        self,
        pending: Mapping[str, object],
        state: str,
        data: Mapping[str, object],
        path: Sequence[Transition],
    ) -> dict | None:
        """Messung vor ``start`` (Wirkung außerhalb der SM, nur für
        Übergaben); der Runner sendet das Ergebnis an die SM."""
        measure = getattr(self.turns, "measure", None)
        if pending["kind"] in self.operations.bindings:
            return None
        if measure is None:
            return None
        return measure(self.handoff(pending, state, data, path))
