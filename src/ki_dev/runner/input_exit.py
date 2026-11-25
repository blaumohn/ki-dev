"""Exit-Code eines Laufs mit ungültiger Eingabe zur Übergabe."""

from __future__ import annotations

from collections.abc import Callable

import typer

from ki_dev.runner.handoff import Handoff


class InputRejections:
    """Abgelehnte Eingaben eines CLI-Aufrufs.

    Der Ausführer hält den Lauf bei jedem Fehler mit ``stopped`` an;
    das Merken an der Übergabe unterscheidet die Ursache.
    """

    def __init__(self, error: tuple[type[Exception], ...]) -> None:
        self._error = error
        self._rejected = False

    def watch(
        self, render: Callable[[Handoff], str]
    ) -> Callable[[Handoff], str]:
        """``render`` unverändert, Ablehnungen werden gemerkt."""
        def watched(handoff: Handoff) -> str:
            try:
                return render(handoff)
            except self._error:
                self._rejected = True
                raise
        return watched

    def choose_exit(self) -> None:
        """Ungültige Eingaben der Übergabe ergeben Exit 2."""
        if self._rejected:
            raise typer.Exit(code=2)
