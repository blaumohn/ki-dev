"""Ops des Review-Musters (``flow/patterns/review.toml``).

Der Katalog nennt dieses Modul als ``ops`` aller Abläufe auf dem
Muster; der Ausführer holt sich hier mit :func:`package_ops`, was
die Zustandsarten des Musters bedeuten: Schreiben und Korrektur
enden mit einem Ereignis aus dem Ablauf, das Review mit einem
geprüften Urteil,
die Entscheidung mit ihrem Ereignis; der Vorlauf ist die
Katalogoperation ``checks.preflight``. Vor den Ops prüft
:func:`~ki_dev.flow_ops.review.verdict_origins.check_verdict_origins`,
dass ``verdict`` aus jedem Review-Zustand des Ablaufs stammen darf.
"""

from __future__ import annotations

from ki_dev.flow.model import Flow
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.flow_ops.review.verdict_origins import (
    check_verdict_origins,
)


def package_ops(flow: Flow) -> ReviewOps:
    review_flow = ReviewFlow(flow)
    check_verdict_origins(review_flow)
    return ReviewOps(review_flow)
