"""Warten auf Halt oder Ende eines Laufs, nur lesend."""

import time
from collections.abc import Callable
from typing import Annotated

import typer

from ki_dev.run_store import RunStore

POLL_S = 5.0
WAIT = Annotated[
    int | None,
    typer.Option(
        "--wait", metavar="SEKUNDEN",
        help="Wartezeit in Sekunden: Status erst bei Halt, Abbruch "
        "oder Ende des Laufs ausgeben. Exit 0 auch nach Ablauf der "
        "Wartezeit; status zeigt dann den Stand des noch "
        "fahrenden Laufs (running oder quota_waiting).",
    ),
]


def wait_until_released(
    store: RunStore, seconds: int, *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Bis zur Freigabe der Schreibsperre warten, höchstens ``seconds``.

    Maßgeblich ist die Sperre, nicht der Datensatz: Die Halt-Notiz
    entsteht nach dem Datensatz, aber noch unter der Sperre.
    """
    if seconds < 1:
        raise ValueError("--wait: mindestens 1 Sekunde angeben")
    deadline = clock() + seconds
    while store.writer_active():
        remaining = deadline - clock()
        if remaining <= 0:
            return
        sleep(min(POLL_S, remaining))
