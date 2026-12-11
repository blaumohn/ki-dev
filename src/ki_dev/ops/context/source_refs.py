"""Quellenverweise einer Übergabe auflösen (Gerüst, ohne Phasenwissen).

Ein ``bd:``-Verweis auf einen Quellen-Bead dieses Projekts mit Sitzung
nennt dem Empfänger die Transkriptdatei und ihre Zeilen; den Inhalt
liest die Rolle selbst, die Übergabe kopiert ihn nicht. Die Datei wird
über die Sitzungs-ID gefunden, den Stand wählt ``source_key``. ``L<n>``
ist die 1-basierte Dateizeile einschließlich Kopfzeile. Was sich nicht
eindeutig auflösen lässt, heißt „nicht auflösbar“ mit Grund und ohne
Pfad; alle übrigen Verweise bleiben wörtlich.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PurePath
from typing import Literal

from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.beads_reader import read_source
from ki_dev.ops.context.beads_scope import bead_ref_id, project_prefix
from ki_dev.ops.context.contract import one_line
from ki_dev.ops.context.source_bead import SourceBead
from ki_dev.source_citations import SOURCE_TYPE
from ki_dev.transcript_files import (
    key_digest,
    session_snapshots,
    snapshot_digest,
)

_ANCHOR = re.compile(r"L(\d+)(?:-L(\d+))?")

ReadSource = Callable[[str], SourceBead | None]
"""Quellen-Bead zur vollen ID; ``None``, wenn bd ihn nicht kennt."""
Snapshots = Callable[[str], list[Path]]
"""Snapshot-Dateien zur Sitzungs-ID."""
ResolveSources = Callable[
    [BeadInput, PurePath], "tuple[ResolvedRef, ...]"
]
"""Verweise eines Vorgangs, Pfade unter dem Transkriptordner des
Empfängers."""


@dataclass(frozen=True)
class ResolvedRef:
    """Ein Verweis wie er in der Übergabe steht. Aufgelöst mit
    ``path`` (und ``lines``, ohne Anker die ganze Datei), nicht
    auflösbar mit ``problem``, sonst wörtlich."""

    ref: str
    path: PurePath | None = None
    lines: tuple[int, int] | None = None
    problem: str | None = None


def source_resolver(workdir: Path, transcripts: Path) -> ResolveSources:
    """Auflösung mit bd im Arbeitsordner und den Snapshots unter
    ``transcripts`` (Host); der angezeigte Ort folgt dem Empfänger."""

    def resolve(
        issue: BeadInput, display_base: PurePath
    ) -> tuple[ResolvedRef, ...]:
        return resolve_refs(
            issue,
            read_source=partial(read_source, workdir=workdir),
            snapshots=partial(session_snapshots, transcripts),
            display_base=display_base,
        )

    return resolve


def resolve_refs(
    issue: BeadInput,
    *,
    read_source: ReadSource,
    snapshots: Snapshots,
    display_base: PurePath,
) -> tuple[ResolvedRef, ...]:
    """Alle ``source_refs`` des Vorgangs in ihrer Reihenfolge."""
    return tuple(
        _resolve(ref, str(issue.id), read_source, snapshots,
                 display_base)
        for ref in issue.source_refs
    )


def ref_line(resolved: ResolvedRef) -> str:
    """Zeile des Bausteins ``source_refs`` für einen Verweis."""
    ref = one_line(resolved.ref)
    if resolved.problem is not None:
        return f"{ref}: nicht auflösbar ({resolved.problem})"
    if resolved.path is None:
        return ref
    if resolved.lines is None:
        return f"{ref}: {resolved.path} (ganze Datei)"
    first, last = resolved.lines
    span = (
        f"Dateizeile {first}"
        if first == last
        else f"Dateizeilen {first}–{last}"
    )
    return f"{ref}: {resolved.path}, {span} (Zeile 1 ist die Kopfzeile)"


def _resolve(
    ref: str,
    own_id: str,
    read: ReadSource,
    snapshots: Snapshots,
    base: PurePath,
) -> ResolvedRef:
    bead_id = bead_ref_id(ref, own_id)
    if bead_id is None or project_prefix(bead_id) != project_prefix(
        own_id
    ):
        return ResolvedRef(ref)
    anchor = _anchor(ref)
    if anchor is False:
        return ResolvedRef(ref)
    source = read(bead_id)
    if source is None:
        return ResolvedRef(ref, problem="Quellen-Bead fehlt")
    if source.issue_type != SOURCE_TYPE or not source.external_ref:
        return ResolvedRef(ref)
    chosen = _snapshot(source, snapshots(source.external_ref))
    if isinstance(chosen, str):
        return ResolvedRef(ref, problem=chosen)
    if anchor is not None and (problem := _outside(anchor, chosen)):
        return ResolvedRef(ref, problem=problem)
    return ResolvedRef(ref, base / chosen.name, anchor)


def _anchor(ref: str) -> tuple[int, int] | Literal[False] | None:
    """Zeilen aus ``#L<von>-L<bis>`` oder ``#L<n>``; ``None`` ohne
    Anker (ganze Datei), ``False`` bei einem anderen Anker."""
    _, hashed, anchor = ref.partition("#")
    if not hashed:
        return None
    match = _ANCHOR.fullmatch(anchor)
    if match is None:
        return False
    first = int(match[1])
    return first, int(match[2] or first)


def _snapshot(source: SourceBead, paths: list[Path]) -> Path | str:
    """Der Snapshot des Quellen-Beads oder der Grund, weshalb es keinen
    eindeutigen gibt; nie still die erste Datei."""
    if not paths:
        session = source.external_ref
        return f"keine Transkriptdatei zur Sitzung {session}"
    if source.source_key is not None:
        digest = key_digest(source.source_key)
        if digest is None:
            return "source_key ungültig"
        paths = [p for p in paths if snapshot_digest(p) == digest]
        if not paths:
            return "Stand aus source_key fehlt"
    if len(paths) > 1:
        return f"mehrdeutig ({len(paths)} Dateien)"
    return paths[0]


def _outside(lines: tuple[int, int], path: Path) -> str | None:
    first, last = lines
    with path.open("rb") as handle:
        count = sum(1 for _ in handle)
    if first < 1 or last < first or last > count:
        return f"Zeilen außerhalb (Datei hat {count} Zeilen)"
    return None
