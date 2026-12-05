"""Warten auf die Kontingent-Zurücksetzung im fahrenden Prozess."""

import time
from collections.abc import Callable, Mapping

DRIVEN = frozenset({"running", "quota_waiting"})
"""Zustände der Region ``halt``, in denen ein Prozess den Lauf fährt."""


def wait_out(
    wait: Mapping, send: Callable[[str], None], *,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Bis ``wait["until"]`` (Unix-Sekunden) schlafen, dann
    ``quota_wait_over`` senden."""
    while (remaining := wait["until"] - clock()) > 0:
        sleep(remaining)
    send("quota_wait_over")
