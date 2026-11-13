"""Executoren aus Profilangaben zusammenstellen."""

from __future__ import annotations

import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import cast

from ki_dev.adapter import manual, mock
from ki_dev.adapter.agent import AgentReviewer, AgentWorker
from ki_dev.adapter.executors import (
    ContainerProcess,
    Effort,
    Executor,
    ExecutorSpec,
    build_executor,
    cli_transports,
    default_launcher,
)
from ki_dev.adapter.executors.contract import TurnBudget
from ki_dev.adapter.registry import executor_specs
from ki_dev.flow_ops.implement.cli_values import (
    _mapping,
    _required_object,
    _text,
)
from ki_dev.flow_ops.implement.config import ROLES, RunConfigError
from ki_dev.run_store import RunStore

ExecutorWrap = Callable[[Executor, str], Executor]


def _unwrapped(executor: Executor, role: str) -> Executor:
    del role
    return executor



def _spec(value: dict[str, object]) -> ExecutorSpec:
    """Deklarierter Executor der Rolle (``executor = NAME``)."""
    name = value.get("executor")
    specs = executor_specs()
    if name not in specs:
        raise RunConfigError(
            f"executor {name!r}: bekannt "
            + ", ".join(sorted(specs))
        )
    return specs[cast(str, name)]



def _has_session(spec: ExecutorSpec) -> bool:
    """CLI-Transporte arbeiten in einer Agentensitzung (aus dem Profil
    oder beim ersten Aufruf angelegt)."""
    return spec.transport in cli_transports()



def adapter_overrides(
    values: list[str],
) -> dict[str, dict[str, object]]:
    """``--adapter [ROLLE=]NAME``: Rollenkonfiguration je ersetzter
    Rolle; ohne ROLLE alle Rollen. Nur Executoren ohne Sitzung."""
    allowed = sessionless_executors()
    result: dict[str, dict[str, object]] = {}
    for value in values:
        role, _, name = value.rpartition("=")
        if name not in allowed:
            raise RunConfigError(
                f"--adapter {value}: per Argument nur "
                f"{', '.join(allowed)}; Executoren mit Sitzung "
                "im Profil festlegen"
            )
        if role and role not in ROLES:
            raise RunConfigError(
                f"--adapter {value}: Rolle {', '.join(ROLES)}"
            )
        for item in (role,) if role else ROLES:
            result[item] = {"executor": name}
    return result



def sessionless_executors() -> tuple[str, ...]:
    """Executoren ohne Sitzungsangaben; nur sie sind per Argument
    (``--adapter``) wählbar, die übrigen stehen im Profil."""
    return tuple(
        sorted(
            name
            for name, spec in executor_specs().items()
            if not _has_session(spec)
        )
    )



def _container_process(
    config: dict[str, object],
) -> ContainerProcess | None:
    """``[container]`` im Profil: Agenten und Prüfbefehle laufen im
    Agent-Container; ohne die Tabelle bleibt der Prozess lokal."""
    if "container" not in config:
        return None
    table = _required_object(config, "container")
    launcher = (
        Path(_text(table, "launcher")).expanduser()
        if "launcher" in table
        else default_launcher()
    )
    if not launcher.is_file():
        raise RunConfigError(
            f"container.launcher: {launcher} fehlt; make setup-runtime "
            "installiert ihn"
        )
    return ContainerProcess(launcher)



def _adapter(
    value: dict[str, object],
    role: str,
    store: RunStore,
    wrap: ExecutorWrap,
    process: ContainerProcess | None = None,
) -> object:
    """Adapter einer Rolle aus ihrer Konfiguration bauen."""
    spec = _spec(value)
    if spec.transport in (manual.CONSOLE, manual.INBOX):
        transport = _transport(spec, store)
        return manual.ManualRelay(transport, role, spec)
    if spec.transport == mock.NAME:
        return _mock(value, role, spec)
    agent = _role(value, spec, process)
    agent["executor"] = wrap(cast(Executor, agent["executor"]), role)
    if agent["session_id"] is None:
        # Ohne Sitzung im Profil legt der erste Aufruf sie an; der Lauf
        # hält sie fest, damit ``resume`` sie fortsetzt.
        agent["session_id"] = store.load_session(role, spec.name)
        agent["on_session"] = partial(
            store.save_session, role, spec.name
        )
    if role == "worker":
        return AgentWorker(**agent, spec=spec)
    return AgentReviewer(**agent, spec=spec)



def _transport(spec: ExecutorSpec, store: RunStore) -> manual.Transport:
    if spec.transport == manual.INBOX:
        return manual.Inbox(store.run_dir / "inbox")
    return manual.Console(
        write=_stdout,
        stdin=lambda: sys.stdin.buffer,
        notice=_stderr,
    )



def _stdout(text: str) -> None:
    sys.stdout.write(text if text.endswith("\n") else f"{text}\n")
    sys.stdout.flush()



def _stderr(text: str) -> None:
    print(text, file=sys.stderr, flush=True)



def _mock(
    value: dict[str, object], role: str, spec: ExecutorSpec
) -> object:
    if role == "worker":
        if "file" in value:
            return mock.MockWorker(spec, path=_text(value, "file"))
        return mock.MockWorker(spec)
    answers = cast(list[str], value.get("answers", ["PASS"]))
    return mock.MockReviewer(spec, list(answers))



def _role(
    value: dict[str, object],
    spec: ExecutorSpec,
    process: ContainerProcess | None = None,
) -> dict[str, object]:
    kwargs: dict[str, object] = {}
    if process is not None:
        kwargs["runner"] = process
    if "executable" in value:
        kwargs["executable"] = _text(value, "executable")
    if "timeout_s" in value:
        kwargs["timeout_s"] = float(cast(float, value["timeout_s"]))
    try:
        effort = Effort(_text(value, "effort"))
        executor = build_executor(spec.transport, **kwargs)
    except ValueError as exc:
        raise RunConfigError(str(exc)) from exc
    return {
        "executor": executor,
        "session_id": (
            _text(value, "session_id")
            if "session_id" in value
            else None
        ),
        "model": _text(value, "model"),
        "effort": effort,
        "budget": _turn_budget(value.get("budget", {})),
    }



def _turn_budget(value: object) -> TurnBudget:
    try:
        return TurnBudget(**_mapping(value, "budget"))
    except (TypeError, ValueError) as exc:
        raise RunConfigError(str(exc)) from exc



