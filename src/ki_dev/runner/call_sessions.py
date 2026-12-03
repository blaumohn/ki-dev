"""Sitzungen neben der Rollensitzung: je Aufruf (``session =
"fresh"``) unter ``<run>/sessions/calls/<rolle>/<operation>.json``, nach
einer Pause an der Kontextgrenze unter
``<run>/sessions/renewed/<rolle>/<schlüssel>.json``. Die Sitzung, die
je Rolle zuletzt geantwortet hat, steht unter
``<run>/sessions/answered/<rolle>.json``."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from ki_dev.adapter.agent import AgentSession
from ki_dev.adapter.contract import TurnExecutor
from ki_dev.run_store import RunStore, RunStoreError, replace_json


@dataclass(frozen=True)
class CallSessions:
    """Sitzungen einer Rolle bei einem Executor, je Schlüssel einer
    Ablage (``kind``)."""

    store: RunStore
    role: str
    executor: str
    kind: str = "calls"

    def session(self, agent: AgentSession, key: str) -> AgentSession:
        """``agent`` mit der Sitzung unter ``key`` statt der Rolle."""
        return agent.for_call(self.load(key), partial(self.save, key))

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

    def _path(self, operation: str) -> Path:
        return self._directory() / f"{_name(operation)}.json"

    def _directory(self) -> Path:
        sessions = self.store.run_dir / "sessions" / self.kind
        return sessions / _name(self.role)


def placement(
    renewal: str | None, operation: str | None, fresh: bool
) -> tuple[str, str] | None:
    """Ablage und Schlüssel der Sitzung eines Aufrufs; ``None``: die
    Rollensitzung. Bei ``fresh`` gilt ``renewal`` nur für die
    pausierte Operation."""
    if renewal is not None and (
        not fresh or renewal.startswith(f"{operation}-")
    ):
        return "renewed", renewal
    if not fresh:
        return None
    if operation is None:
        raise RunStoreError("Übergabe ohne Operationskennung")
    return "calls", operation


def note_answer(
    store: RunStore, role: str | None, executor: TurnExecutor
) -> None:
    """Nach jeder Antwort: Sitzung, die für die Rolle zuletzt
    geantwortet hat."""
    if role is None or not isinstance(executor, AgentSession):
        return
    replace_json(
        _answered_path(store, role),
        {
            "executor": executor.spec.name,
            "session_id": executor.session_id,
        },
    )


def quota_session(
    store: RunStore,
    role: str,
    agent: TurnExecutor,
    call: TurnExecutor,
    renewed: bool,
) -> TurnExecutor:
    """Das Kontingent gilt kontoweit, sein Messwert liegt aber an
    einer Sitzung, die schon geantwortet hat: die des Aufrufs bei
    erneuerter Sitzung mit Kennung, sonst die letzte der Rolle.
    ``agent`` trägt die Rollensitzung, ``call`` die des Aufrufs."""
    if call is agent or not isinstance(agent, AgentSession):
        return agent
    if renewed and getattr(call, "session_id", None):
        return call
    answered = _answered_session(store, role, agent.spec.name)
    return replace(agent, session_id=answered or agent.session_id)


def starts_renewal(
    executor: TurnExecutor, place: tuple[str, str] | None
) -> bool:
    """Der Aufruf beginnt die nach einer Pause neue Sitzung."""
    return (
        isinstance(executor, AgentSession)
        and executor.session_id is None
        and place is not None
        and place[0] == "renewed"
    )


def _answered_session(
    store: RunStore, role: str, executor: str
) -> str | None:
    """``None`` ohne Antwort der Rolle und wenn die letzte von einem
    anderen Executor stammt (``--adapter``)."""
    path = _answered_path(store, role)
    if not path.exists():
        return None
    record = store._load_json(path)
    if isinstance(record, dict) and record.get("executor") != executor:
        return None
    return store._read_session(path, role, executor)


def _answered_path(store: RunStore, role: str) -> Path:
    sessions = store.run_dir / "sessions" / "answered"
    return sessions / f"{_name(role)}.json"


def _name(value: str) -> str:
    if value in {"", ".", ".."} or Path(value).name != value:
        raise RunStoreError("ungueltiger Name im Sitzungspfad")
    return value
