"""Bau-Vorbereitung beim Start: Befehle aus ``[[prepare]]`` des Profils.

Der Start führt sie vor dem ersten Agentenaufruf im Arbeitsordner und
im Container des Laufs aus; ``resume`` wiederholt sie nicht, ihr
Ergebnis liegt im bestehenden Arbeitsordner.
"""

from __future__ import annotations

import shlex
from collections.abc import Sequence
from pathlib import Path

from ki_dev.adapter.executors import ProcessRunner, TurnStatus
from ki_dev.adapter.executors.contract import TurnResult
from ki_dev.process_text import bounded, clean
from ki_dev.run_store import RunStore
from ki_dev.runner.package_store import require_new

# Grenzen dieser Meldung, wie im Vorlaufbericht.
ARGV_CHARS = 100
OUTPUT_CHARS = 1200


class PrepareError(ValueError):
    """Ein Vorbereitungsbefehl ist gescheitert; der Start bricht ab."""


def prepare_run(
    store: RunStore,
    process: ProcessRunner | None,
    commands: Sequence[dict],
    workdir: Path,
) -> None:
    """Befehle der Reihe nach ausführen; beim ersten Fehlschlag
    abbrechen, spätere laufen nicht."""
    require_new(store)
    if not commands:
        return
    if process is None:
        raise ValueError("prepare: verlangt [container]")
    for index, item in enumerate(commands):
        argv = list(item["argv"])
        result = process(
            argv, stdin="", cwd=workdir, timeout_s=item["timeout_s"],
        )
        if result.status is not TurnStatus.OK:
            raise PrepareError(_message(index, item, argv, result))


def _message(
    index: int, item: dict, argv: list[str], result: TurnResult
) -> str:
    command = bounded(shlex.join(argv), ARGV_CHARS, inline=True)
    output = bounded(
        clean(
            result.stdout + result.stderr + (result.error or "")
        ).strip(),
        OUTPUT_CHARS,
    )
    return (
        f"prepare.{index}: {_outcome(item, result)}: {command}\n"
        f"{output}"
    )


def _outcome(item: dict, result: TurnResult) -> str:
    if result.status is TurnStatus.START_ERROR:
        return "Startfehler"
    if result.status is TurnStatus.TIMEOUT:
        return f"Zeitgrenze {item['timeout_s']:g} s"
    if result.status is TurnStatus.NONZERO_EXIT:
        return f"exit={result.exit_code}"
    raise ValueError(f"prepare: unbekannter Ausgang {result.status}")
