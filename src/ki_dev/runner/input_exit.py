"""Exit-Code eines Laufs, der an der Bead-Eingabe hält."""

from __future__ import annotations

from collections.abc import Callable

import typer

from ki_dev.runner.handoff import Handoff


class InputRejections:
    """Abgelehnte Bead-Eingaben eines CLI-Aufrufs.

    Der Ausführer hält den Lauf bei jedem Fehler mit ``stopped`` an;
    das Merken an der Übergabe unterscheidet die Ursache.
    """

    def __init__(self, error: type[Exception]) -> None:
        """``error``: Ablehnung der Bead-Eingabeprüfung."""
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
        """Hält ``start`` oder ``resume`` vor dem ersten
        Agentenaufruf, weil die Bead-Eingabe ungültig ist, endet der
        Aufruf mit Exit 2.

        Das gilt für jede Meldung der Bead-Eingabeprüfung. Andere
        Ergebnisse behalten ihren Exit-Code.
        """
        if self._rejected:
            raise typer.Exit(code=2)
