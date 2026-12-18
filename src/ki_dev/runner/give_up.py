"""Angehaltenen Lauf ausdrücklich aufgeben (``give-up``).

Beendet den Lauf über die Kante ``give_up`` der Lauf-Maschine
(``runner/run.toml``); als beendeter Lauf hält er kein Agent-Image mehr
(:mod:`ki_dev.runner.held_images`). Gebraucht werden nur Ablauf,
Modellklasse und Laufdaten: kein Profil, kein Arbeitsbaum, kein
Executor. Offene Reservierungen bucht das Aufgeben nicht nach.
"""

from __future__ import annotations

from ki_dev.flow.model import Flow
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.history import status_document
from ki_dev.runner.package_store import PackageStore
from ki_dev.runner.protocol import RunModel


def give_up(flow: Flow, model: type[RunModel], store: RunStore) -> dict:
    """Lauf beenden und sein Statusdokument liefern. Ein unbekannter
    oder beendeter Lauf wird vor der Schreibsperre abgewiesen und
    bekommt keine Sperrdatei."""
    record = store.load_record()
    if not isinstance(record, dict):
        raise RunStoreError(f"Lauf {store.run_id}: Datensatz fehlt")
    _require_open(store, record.get("status"))
    RunGiveUp(flow, model, store).give_up()
    return status_document(store)


class RunGiveUp(PackageStore):
    """Lauf-Maschine eines gespeicherten Laufs, nur zum Beenden."""

    def __init__(
        self, flow: Flow, model: type[RunModel], store: RunStore
    ) -> None:
        self.flow, self.store = flow, store
        self._bind_machine(flow, model)

    def give_up(self) -> None:
        with self.store.acquire_writer():
            self._load()
            # Der Lauf kann seit dem ersten Lesen geendet haben.
            _require_open(self.store, self.status)
            self._send("give_up")
            self._save()


def _require_open(store: RunStore, status: object) -> None:
    if status == "finished":
        raise RunStoreError(f"Lauf {store.run_id} ist bereits beendet")
