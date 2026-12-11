"""Empfänger einer Übergabe: Bote oder Agent, mit oder ohne Sperre für
Unter-Agenten, Ort der Transkripte. Alles folgt dem Executor der Rolle
des Zustands."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import PurePath

from ki_dev.adapter.contract import TurnExecutor
from ki_dev.adapter.manual import ManualRelay
from ki_dev.flow.model import Flow
from ki_dev.run_store import RunStoreError
from ki_dev.runner.call_schema import role_of
from ki_dev.xdg_paths import CONTAINER_TRANSCRIPTS, transcripts_dir


def relayed(
    executors: Mapping[str | None, TurnExecutor], flow: Flow, state: str
) -> bool:
    """Ein Bote (``ManualRelay``, Adapter manual) überbringt die
    Übergabe in ``state``. Ohne Rolle (Entscheidung des Menschen) ist
    der Mensch der Bote; eine Rolle ohne Executor ist ein Fehler."""
    role = _executor_role(executors, flow, state)
    return role is None or isinstance(executors[role], ManualRelay)


def subagents_locked(
    executors: Mapping[str | None, TurnExecutor], flow: Flow, state: str
) -> bool:
    """Der Executor der Rolle in ``state`` sperrt Unter-Agenten
    technisch (``locks_subagents``); dann entfällt die Bitte in der
    Übergabe. Ohne Rolle (Entscheidung des Menschen) gibt es keine
    Sperre; eine Rolle ohne Executor ist ein Fehler."""
    role = _executor_role(executors, flow, state)
    return role is not None and executors[role].locks_subagents


def transcripts_base(
    executors: Mapping[str | None, TurnExecutor],
    flow: Flow,
    state: str,
    *,
    container: bool,
) -> PurePath:
    """Transkriptordner aus Sicht des Empfängers in ``state``: im
    Container-Lauf für eine Agentenrolle der eingebundene Ort, für
    lokale Rollen und den Boten der Ordner des Hosts."""
    if container and not relayed(executors, flow, state):
        return CONTAINER_TRANSCRIPTS
    return transcripts_dir()


def _executor_role(
    executors: Mapping[str | None, TurnExecutor], flow: Flow, state: str
) -> str | None:
    role = role_of(flow, state)
    if role is not None and role not in executors:
        raise RunStoreError(
            f"{state}: kein Executor für die Rolle {role}"
        )
    return role
