"""Sitzungen frischer Aufrufe (``session = "fresh"``), abgelegt unter
``<run>/sessions/calls/<rolle>/<operation>.json``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ki_dev.run_store import RunStore, RunStoreError


@dataclass(frozen=True)
class CallSessions:
    """Sitzungen je Operation einer Rolle bei einem Executor."""

    store: RunStore
    role: str
    executor: str

    def save(self, operation: str, session_id: str) -> None:
        """Einmal je Operation, damit ``resume`` sie fortsetzt."""
        self.store._write_once(
            self._path(operation),
            {"executor": self.executor, "session_id": session_id},
        )

    def load(self, operation: str) -> str | None:
        """Sitzung der Operation; ``None`` vor ihrem ersten
        erfolgreichen Aufruf."""
        return self.store._read_session(
            self._path(operation), operation, self.executor
        )

    def latest(self) -> str | None:
        """Zuletzt angelegte Sitzung der Rolle (Operationskennungen
        sind aufsteigend); ``None``, wenn es keine gibt oder sie von
        einem anderen Executor stammt (``--adapter``)."""
        paths = sorted(self._directory().glob("*.json"))
        if not paths:
            return None
        record = self.store._load_json(paths[-1])
        if (
            isinstance(record, dict)
            and record.get("executor") != self.executor
        ):
            return None
        return self.load(paths[-1].stem)

    def _path(self, operation: str) -> Path:
        return self._directory() / f"{_name(operation)}.json"

    def _directory(self) -> Path:
        calls = self.store.run_dir / "sessions" / "calls"
        return calls / _name(self.role)


def _name(value: str) -> str:
    if value in {"", ".", ".."} or Path(value).name != value:
        raise RunStoreError("ungueltiger Name im Sitzungspfad")
    return value
