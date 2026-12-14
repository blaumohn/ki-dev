"""Auswahl einer Sitzung für ``show`` und ``export``: ID mit
Anbieter, Nummer der Liste oder ausdrücklicher Snapshot.

Lese- und Aufruffehler enden mit Exitcode 1 bzw. 2; Diagnosen nennen
nie Inhalte.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

from ki_dev.adapter.executors.session_parts import SessionPartsError
from ki_dev.adapter.executors.session_transcript import (
    SessionTranscript,
    TranscriptError,
    TranscriptRequestError,
)
from ki_dev.adapter.executors.transcript import (
    read_ref,
    read_session_transcript,
    validate_session_request,
)
from ki_dev.session_filter import (
    configured_exclude_cwd,
    with_automatic,
    with_automatic_parts,
)
from ki_dev.session_list import pick_ref
from ki_dev.session_output import fail
from ki_dev.session_snapshot import SnapshotError, read_snapshot


def select_session(
    session_id: str | None,
    agent: str | None,
    snapshot: Path | None,
    nr: int | None,
    include_tests: bool = False,
) -> tuple[SessionTranscript, str | None, bool]:
    """Genau eine Auswahl: ID mit Anbieter, Nummer oder Snapshot.

    Liefert Transkript, gespeicherten Titel und ob der Kopf
    ``model_usage`` nennt; Rohquellen nennen es immer.
    """
    if nr is not None:
        if session_id is not None or snapshot is not None:
            fail("-n nicht mit SESSION_ID/--snapshot mischen", code=2)
        ref = pick_ref(agent, nr, include_tests)
        loaded_ref = loaded(read_ref, ref)
        excludes = loaded(configured_exclude_cwd)
        return with_automatic(loaded_ref, ref, excludes), None, True
    if include_tests:
        fail("--include-tests gilt bei show/export nur mit -n", code=2)
    if snapshot is not None:
        if session_id is not None or agent is not None:
            fail(
                "--snapshot nicht mit SESSION_ID/--agent mischen",
                code=2,
            )
        try:
            stored = read_snapshot(snapshot)
        except SnapshotError as exc:
            fail(f"Snapshot nicht verwendbar: {exc}", code=1)
        return (
            stored.transcript,
            stored.title,
            stored.model_usage_recorded,
        )
    if session_id is None or agent is None:
        fail(
            "SESSION_ID mit --agent, -n NR oder --snapshot DATEI "
            "angeben",
            code=2,
        )
    check_request(agent, session_id)
    parts = ((_read(agent, session_id), None),)
    excludes = loaded(configured_exclude_cwd)
    [(transcript, _)] = loaded(with_automatic_parts, parts, excludes)
    return transcript, None, True


def check_request(agent: str, session_id: str) -> None:
    try:
        validate_session_request(agent, session_id)
    except TranscriptRequestError as exc:
        fail(str(exc), code=2)


def _read(agent: str, session_id: str) -> SessionTranscript:
    try:
        return read_session_transcript(agent, session_id)
    except SessionPartsError as exc:
        fail(
            f"Sitzung liegt in {exc.count} Teilen (je Projektordner "
            "einer): `session transcript SESSION_ID --agent "
            f"{agent}` legt je Teil einen Snapshot an; diesen mit "
            "--snapshot DATEI anzeigen oder exportieren",
            code=1,
        )
    except TranscriptError as exc:
        _unusable(exc)


def loaded[T](read: Callable[..., T], *args: object) -> T:
    """Leser aufrufen; Lesefehler enden mit Exit 1."""
    try:
        return read(*args)
    except TranscriptError as exc:
        _unusable(exc)


def _unusable(exc: TranscriptError) -> NoReturn:
    details = "\n".join(f"  {problem}" for problem in exc.problems)
    fail(f"Sitzung nicht verwendbar:\n{details}", code=1)
