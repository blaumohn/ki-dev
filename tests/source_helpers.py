"""Quellenauflösung für Rendering-Tests ohne bd und Transkripte."""

from pathlib import PurePath

from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.source_refs import ResolvedRef

TRANSCRIPTS = PurePath("/transkripte")
"""Transkriptordner des Empfängers in Tests."""


def verbatim_sources(
    issue: BeadInput, _base: PurePath
) -> tuple[ResolvedRef, ...]:
    """Jeder Verweis wörtlich, wie ohne Quellen-Bead."""
    return tuple(ResolvedRef(ref) for ref in issue.source_refs or ())
