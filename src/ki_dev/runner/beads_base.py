"""Driftbasis der Vorgänge: eigene Schreibzüge, fremde Änderungen.

``beads_base`` ist der Beads-Stand, gegen den eine Fortsetzung Drift
prüft. Ein Zug einer Rolle mit ``beads = "write"`` verschiebt ihn auf
den Stand nach dem Zug, wenn sich im Zugfenster nur der Ziel-Vorgang
oder Vorgänge außerhalb der Lesemenge geändert haben. ``run_base``
bleibt die Basis des Laufdeltas; eigene Züge verschieben sie nicht.
"""

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

from ki_dev.deltas import (
    ChangeMedium,
    DeltaCommandError,
    RefBoundary,
    VcsRef,
    build_beads_delta,
    capture_beads_ref,
)
from ki_dev.deltas.ref_schema import ref_problems
from ki_dev.flow.model import Flow
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.beads import beads_access
from ki_dev.runner.handoff import Handoff

ACCEPTED = (
    "run_base", "round_base", "reviewed_refs", "beads_base", "frozen",
)
"""Laufdaten, die eine Annahme mit --accept-beads verschiebt."""


@dataclass(frozen=True)
class BeadsBase:
    """Zugbeginn ablegen und nach dem Zug die Driftbasis verschieben."""

    workdir: Path
    store: RunStore
    read_set: Callable[[], list[str]]

    def turn_started(self, flow: Flow, handoff: Handoff) -> None:
        """Den ersten Zugbeginn einer Operation festhalten; eine
        Wiederholung nach ``resume --answer`` lässt ihn stehen."""
        if not self._writes(flow, handoff):
            return
        operation = str(handoff.operation)
        if self.store.load_turn_base("beads", operation) is not None:
            return
        try:
            start = capture_beads_ref(self.workdir)
        except DeltaCommandError as exc:
            raise _uncaptured(handoff, exc) from exc
        self.store.write_turn_base("beads", operation, asdict(start))

    def turn_finished(
        self, flow: Flow, handoff: Handoff, data: Mapping[str, object]
    ) -> dict:
        """Neue Laufdaten nach dem Zug: ``beads_base`` und ``task``
        mit neuer Lesemenge, bei Drift keine."""
        if not self._writes(flow, handoff):
            return {}
        base = data_base(data)
        start = load_beads_turn(self.store, str(handoff.operation))
        if base is None or start is None:
            raise RunStoreError(
                f"{handoff.state}: Zugbeginn der Beads fehlt"
            )
        update: dict = {}
        try:
            now = capture_beads_ref(self.workdir)
            if now.value != base.value:
                if window_check(
                    self.store, self.workdir, data, base, start, now
                ) is not None:
                    return {}
                advance(update, now, ("beads_base",))
        except DeltaCommandError as exc:
            raise _uncaptured(handoff, exc) from exc
        update["task"] = {
            **_task(data), "beads_read_set": self.read_set(),
        }
        return update

    def _writes(self, flow: Flow, handoff: Handoff) -> bool:
        return (beads_access(flow, handoff.state) == "write"
                and data_base(handoff.data) is not None)


def _uncaptured(handoff: Handoff, exc: Exception) -> RunStoreError:
    return RunStoreError(
        f"Beads-Stand nicht erfassbar: {handoff.state}: {exc}"
    )


def beads_drift(
    store: RunStore, flow: Flow, state: str,
    data: dict, pending: Mapping[str, object] | None,
    accepted: str | None, workdir: Path,
) -> str | None:
    """Drift seit der Basis prüfen; verlangt genau einen Stand, und
    eine Annahme dieses Stands verschiebt alle Beads-Referenzen."""
    base = data_base(data)
    if base is None:
        return None
    note = None
    try:
        now = capture_beads_ref(workdir)
        if now.value == base.value:
            return None
        start = None
        if (pending is not None
                and beads_access(flow, state) == "write"):
            start = load_beads_turn(store, str(pending["id"]))
        if start is not None:
            required = window_check(
                store, workdir, data, base, start, now
            )
        else:
            required = now
            ids = foreign_changes(
                workdir, base, now, _task(data).get("beads_read_set"),
            )
            if ids is not None and accepted != now.value:
                record_ignored(store, base, now, ids)
                required = None
                note = "Fremde Vorgänge geändert: " + ", ".join(ids)
        if required is None:
            return note
        delta = build_beads_delta(
            workdir, RefBoundary(base, required)
        )
    except DeltaCommandError as exc:
        raise RunStoreError(
            f"Beads-Stand nicht prüfbar: {exc}"
        ) from exc
    if accepted != required.value:
        raise RunStoreError(
            "Beads geändert seit der Laufbasis:\n"
            f"{delta.summary}\n"
            f"Übernehmen mit: --accept-beads {required.value}"
        )
    store.write_handoff(f"beads-accepted-{required.value}", {
        "base": base.value, "result": required.value,
        "summary": delta.summary,
    })
    changed = [item.issue_id for item in delta.issues]
    data["changed_beads"] = changed
    advance(data, required, ACCEPTED)
    return ", ".join(sorted(set(changed)))


def window_check(
    store: RunStore, workdir: Path, data: Mapping[str, object],
    base: VcsRef, start: VcsRef, now: VcsRef,
) -> VcsRef | None:
    """Offener Schreibzug: vor Zugbeginn zählt die ganze Lesemenge,
    im Zugfenster die Lesemenge ohne Ziel-Vorgang. Liefert den einen
    verlangten Stand, ohne Drift ``None``."""
    scope = _task(data).get("beads_read_set")
    required = None
    if base.value != start.value:
        ids = foreign_changes(workdir, base, start, scope)
        if ids is None:
            required = start
        elif ids:
            record_ignored(store, base, start, ids)
    if start.value != now.value:
        target = data.get("bead_id")
        inner = None if scope is None else [
            item for item in scope if item != target
        ]
        if foreign_changes(workdir, start, now, inner) is None:
            return now
    return required


def foreign_changes(
    workdir: Path, base: VcsRef, ref: VcsRef,
    scope: list[str] | None,
) -> list[str] | None:
    """Sortierte geänderte Vorgänge, wenn keiner in ``scope`` liegt;
    sonst und ohne ``scope`` (ältere Laufdaten) ``None``."""
    if scope is None:
        return None
    delta = build_beads_delta(workdir, RefBoundary(base, ref))
    changed = sorted({item.issue_id for item in delta.issues})
    if set(changed) & set(scope):
        return None
    return changed


def advance(data: dict, ref: VcsRef, names: tuple[str, ...]) -> None:
    """Die eine Stelle, die Beads-Referenzen der Laufdaten setzt."""
    value = asdict(ref)
    for name in names:
        if name == "beads_base":
            data[name] = value
        elif name == "frozen":
            # Eingefrorener Stand der Finalisierung: der Wert ist ein
            # String, kein {"beads": …}.
            if data.get(name) is not None:
                data[name] = {
                    **data[name], "reviewed_beads_commit": ref.value,
                }
        elif data.get(name) is not None:
            data[name] = {**data[name], "beads": value}


def record_ignored(
    store: RunStore, base: VcsRef, ref: VcsRef, ids: list[str]
) -> None:
    """Hingenommene fremde Änderungen außerhalb der Lesemenge."""
    store.write_message(f"beads-ignored-{ref.value}", {
        "kind": "beads_ignored", "base": base.value,
        "result": ref.value, "issue_ids": ids,
    })


def data_base(data: Mapping[str, object]) -> VcsRef | None:
    """Driftbasis der Laufdaten; ältere Läufe ohne ``beads_base``
    prüfen gegen ``run_base.beads``."""
    if "beads_base" in data:
        return _ref(data["beads_base"], "beads_base")
    refs = data.get("run_base")
    if isinstance(refs, Mapping) and refs.get("beads") is not None:
        return _ref(refs["beads"], "run_base.beads")
    return None


def load_beads_turn(store: RunStore, operation: str) -> VcsRef | None:
    value = store.load_turn_base("beads", operation)
    if value is None:
        return None
    return _ref(value, f"beads-turns/{operation}")


def _ref(value: object, path: str) -> VcsRef:
    if problems := ref_problems(value, ChangeMedium.BEADS, path):
        raise RunStoreError("; ".join(problems))
    if isinstance(value, Mapping):
        value = value["value"]
    return VcsRef(ChangeMedium.BEADS, str(value))


def _task(data: Mapping[str, object]) -> Mapping[str, object]:
    task = data.get("task")
    return task if isinstance(task, Mapping) else {}
