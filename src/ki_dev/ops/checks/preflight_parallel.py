"""Prüfungen eines Vorlaufs mit höchstens ``parallel`` gleichzeitig.

Ausführungsteil von ``run_preflight`` (``ki_dev.ops.checks.preflight``):
Der Vorlauf entscheidet, welche Prüfungen starten; dieses Modul führt
sie aus und liefert die Ergebnisse in Eingabereihenfolge, unabhängig
davon, wann sie enden. Der Einzelaufruf bleibt beim vorhandenen
Runner (lokal über Plumbum oder je Aufruf ein eigener Container);
Zeitgrenze und Fehlerarten gelten je Prüfung wie dort.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor

from .preflight_config import CommandResult, CommandSpec


def run_specs(
    specs: Sequence[CommandSpec],
    run_one: Callable[[CommandSpec], CommandResult],
    parallel: int,
) -> list[CommandResult]:
    """``run_one`` je Prüfung, höchstens ``parallel`` gleichzeitig.

    ``parallel`` 1 läuft seriell im aufrufenden Thread. Ein
    fehlgeschlagenes Ergebnis bricht die übrigen nicht ab. Eine
    unerwartete Ausnahme eines Einzelaufrufs geht unverändert weiter:
    noch nicht gestartete Prüfungen starten dann nicht mehr, laufende
    enden regulär.
    """
    if parallel == 1:
        return [run_one(spec) for spec in specs]
    pool = ThreadPoolExecutor(max_workers=parallel)
    try:
        futures = [pool.submit(run_one, spec) for spec in specs]
        return [future.result() for future in futures]
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def serialized(
    callback: Callable[[str], None] | None,
) -> Callable[[str], None] | None:
    """``callback`` unter einem Lock, damit gleichzeitig startende
    Prüfungen ihre Fortschrittszeilen nicht ineinander schreiben."""
    if callback is None:
        return None
    lock = threading.Lock()

    def locked(line: str) -> None:
        with lock:
            callback(line)

    return locked
