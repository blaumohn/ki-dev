"""Kommandozeile ``ki-dev session``: auflisten, ablegen, anzeigen,
exportieren, Äußerungen ausgeben.

Auswahl per expliziter ID und Anbieter, Nummer der Liste (``-n``)
oder ausdruecklichem Snapshot; Suche und Katalog gehoeren zu 70u.3.
Nur ``transcript`` schreibt ins Archiv. Diagnosen gehen
ausschliesslich nach stderr und nennen nie Inhalte.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from ki_dev.adapter.executors.session_parts import SessionPartsError
from ki_dev.adapter.executors.session_transcript import (
    SessionTranscript,
    TranscriptError,
    TranscriptRequestError,
)
from ki_dev.adapter.executors.transcript import (
    read_ref,
    read_session_parts,
    read_session_transcript,
    validate_session_request,
)
from ki_dev.session_archive import ArchivePeriod, archive_sessions
from ki_dev.session_filter import (
    configured_exclude_cwd,
    with_automatic,
    with_automatic_parts,
)
from ki_dev.session_list import (
    INCLUDE_TESTS_OPTION,
    NR_OPTION,
    list_sessions,
    pick_ref,
)
from ki_dev.session_output import (
    OutputExistsError,
    fail,
    print_rich,
    require_new_files,
    write_bytes,
    write_new_files,
)
from ki_dev.session_snapshot import (
    SnapshotError,
    SnapshotTitleError,
    read_snapshot,
    serialize_snapshot,
    validate_title,
)
from ki_dev.session_snapshot_store import store_snapshot
from ki_dev.session_view import (
    transcript_markdown,
    transcript_renderable,
)
from ki_dev.utterances import (
    UtteranceError,
    read_utterances,
    summary_line,
    to_jsonl,
)
from ki_dev.xdg_paths import transcripts_dir


class ExportFormat(StrEnum):
    MARKDOWN = "markdown"
    JSONL = "jsonl"


app = typer.Typer(
    help=(
        "Sitzungen auflisten, ablegen, anzeigen, exportieren oder "
        "Äußerungen ausgeben."
    ),
    no_args_is_help=True,
    add_completion=False,
)

OPTIONAL_SESSION_ARG = Annotated[
    str | None,
    typer.Argument(
        metavar="[SESSION_ID]",
        help="Sitzungs-ID (mit --agent).",
        show_default=False,
    ),
]
OPTIONAL_AGENT_OPTION = Annotated[
    str | None,
    typer.Option(
        "--agent",
        metavar="AGENT",
        help="Anbieter der Sitzung (codex oder claude).",
        show_default=False,
    ),
]
SNAPSHOT_OPTION = Annotated[
    Path | None,
    typer.Option(
        "--snapshot",
        metavar="DATEI",
        help="Gespeicherten Snapshot statt Rohsitzung lesen.",
        show_default=False,
    ),
]


app.command("list")(list_sessions)


@app.command("transcript")
def transcript(
    session_id: OPTIONAL_SESSION_ARG = None,
    agent: OPTIONAL_AGENT_OPTION = None,
    title: Annotated[
        str | None,
        typer.Option(
            "--title",
            metavar="TITEL",
            help="Optionaler Titel für Kopfzeile und Dateiname.",
        ),
    ] = None,
    directory: Annotated[
        Path | None,
        typer.Option(
            "--dir",
            metavar="ORDNER",
            help="Snapshot-Ordner; Vorgabe ki-dev/transcripts unter "
            "XDG_DATA_HOME bzw. ~/.local/share.",
        ),
    ] = None,
    since: Annotated[
        str | None,
        typer.Option(
            "--since", help="Letzte Aktivität ab UTC-Datum/Zeit."
        ),
    ] = None,
    until: Annotated[
        str | None,
        typer.Option(
            "--until", help="Bis UTC-Tag inkl. oder Zeitpunkt exkl."
        ),
    ] = None,
    all_sessions: Annotated[
        bool, typer.Option("--all", help="Alle Sitzungen nach Filter.")
    ] = False,
    include_tests: INCLUDE_TESTS_OPTION = False,
) -> None:
    """Eine Sitzung oder alle Sitzungen eines Zeitraums archivieren.

    Ohne Titel: YYMMDDTHH_agent_sid8.jsonl; liegt eine Claude-ID in
    mehreren Projektordnern, je Teil ein Snapshot mit -teilN.
    --since/--until wählen nach letzter protokollierter Aktivität,
    --all ohne Zeitgrenze. Gleicher Stand wird wiederverwendet, ein
    neuer erhält ein Suffix, nie überschreibend. Gibt die Pfade aus.
    """
    directory = directory or transcripts_dir()
    period = ArchivePeriod.parse(since, until)
    if title is not None:
        _check_title(title)
    batch = all_sessions or since is not None or until is not None
    if batch:
        if session_id is not None:
            fail(
                "SESSION_ID nicht mit --all/--since/--until mischen",
                code=2,
            )
        archive_sessions(agent, directory, title, period, include_tests)
        return
    if session_id is None or agent is None:
        fail(
            "SESSION_ID mit --agent oder --since/--all angeben", code=2
        )
    if include_tests:
        fail("--include-tests gilt für --since/--until/--all", code=2)
    _check_request(agent, session_id)
    parts = _loaded(
        with_automatic_parts,
        _loaded(read_session_parts, agent, session_id),
        _loaded(configured_exclude_cwd),
    )
    for loaded, part in parts:
        try:
            path = store_snapshot(loaded, title, directory, part)
        except SnapshotError as exc:
            fail(f"Snapshot fehlgeschlagen: {exc}", code=1)
        typer.echo(path.as_posix())


def _check_request(agent: str, session_id: str) -> None:
    try:
        validate_session_request(agent, session_id)
    except TranscriptRequestError as exc:
        fail(str(exc), code=2)


def _check_title(title: str) -> None:
    try:
        validate_title(title)
    except SnapshotTitleError as exc:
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


def _loaded[T](read: Callable[..., T], *args: object) -> T:
    """Leser aufrufen; Lesefehler enden mit Exit 1."""
    try:
        return read(*args)
    except TranscriptError as exc:
        _unusable(exc)


def _unusable(exc: TranscriptError) -> NoReturn:
    details = "\n".join(f"  {problem}" for problem in exc.problems)
    fail(f"Sitzung nicht verwendbar:\n{details}", code=1)


@app.command("show")
def show(
    session_id: OPTIONAL_SESSION_ARG = None,
    agent: OPTIONAL_AGENT_OPTION = None,
    snapshot: SNAPSHOT_OPTION = None,
    nr: NR_OPTION = None,
    include_tests: INCLUDE_TESTS_OPTION = False,
    pager: Annotated[
        bool,
        typer.Option(
            "--pager",
            help="Am Terminal im Pager von Rich anzeigen.",
        ),
    ] = False,
) -> None:
    """Sitzung lesbar anzeigen (schreibt nichts).

    Titel, Anbieter/Sitzung und Zeit einmal, danach Rollen und
    Markdown-Beiträge. Umgeleitete Ausgabe ist ungekürzt und ohne
    Farbcodes; --pager wirkt nur am Terminal.
    """
    loaded, title = _select(
        session_id, agent, snapshot, nr, include_tests
    )
    print_rich(transcript_renderable(loaded, title), pager=pager)


@app.command("export")
def export(
    output_format: Annotated[
        ExportFormat,
        typer.Option("--format", help="Ausgabeformat."),
    ],
    session_id: OPTIONAL_SESSION_ARG = None,
    agent: OPTIONAL_AGENT_OPTION = None,
    snapshot: SNAPSHOT_OPTION = None,
    nr: NR_OPTION = None,
    include_tests: INCLUDE_TESTS_OPTION = False,
    title: Annotated[
        str | None,
        typer.Option(
            "--title",
            metavar="TITEL",
            help="Optionaler Titel.",
            show_default=False,
        ),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            metavar="DATEI",
            help="Neue Datei statt stdout (nie überschrieben).",
            show_default=False,
        ),
    ] = None,
) -> None:
    """Sitzung als Markdown oder JSONL ausgeben (ohne Archiv).

    JSONL folgt dem Snapshot-Vertrag (Kopf, dann Nachrichten); Markdown
    enthält denselben Transkriptinhalt. Diagnosen nur auf stderr.
    """
    if title is not None:
        _check_title(title)
    loaded, stored_title = _select(
        session_id, agent, snapshot, nr, include_tests
    )
    chosen = title or stored_title
    if output_format is ExportFormat.JSONL:
        data = _serialized(loaded, chosen)
    else:
        data = transcript_markdown(loaded, chosen).encode("utf-8")
    try:
        write_bytes(data, output)
    except OutputExistsError as exc:
        fail(str(exc), code=1)
    except OSError as exc:
        fail(f"Ausgabe nicht schreibbar ({type(exc).__name__})", code=1)


def _select(
    session_id: str | None,
    agent: str | None,
    snapshot: Path | None,
    nr: int | None,
    include_tests: bool = False,
) -> tuple[SessionTranscript, str | None]:
    """Genau eine Auswahl: ID mit Anbieter, Nummer oder Snapshot."""
    if nr is not None:
        if session_id is not None or snapshot is not None:
            fail("-n nicht mit SESSION_ID/--snapshot mischen", code=2)
        ref = pick_ref(agent, nr, include_tests)
        loaded = _loaded(read_ref, ref)
        excludes = _loaded(configured_exclude_cwd)
        return with_automatic(loaded, ref, excludes), None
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
        return stored.transcript, stored.title
    if session_id is None or agent is None:
        fail(
            "SESSION_ID mit --agent, -n NR oder --snapshot DATEI "
            "angeben",
            code=2,
        )
    _check_request(agent, session_id)
    parts = ((_read(agent, session_id), None),)
    excludes = _loaded(configured_exclude_cwd)
    [(loaded, _)] = _loaded(with_automatic_parts, parts, excludes)
    return loaded, None


def _serialized(loaded: SessionTranscript, title: str | None) -> bytes:
    try:
        return serialize_snapshot(loaded, title)
    except SnapshotError as exc:
        fail(f"Export fehlgeschlagen: {exc}", code=1)


@app.command("utterances")
def utterances(
    directory: Annotated[
        Path, typer.Argument(metavar="DIR", help="Snapshot-Ordner.")
    ],
    output: Annotated[
        Path,
        typer.Option(metavar="DATEI", help="Neue Datei: Äußerungen."),
    ],
    rejected: Annotated[
        Path,
        typer.Option(
            metavar="DATEI", help="Neue Datei: Ausgesondertes."
        ),
    ],
) -> None:
    """Äußerungen des Menschen aus Snapshots als JSONL ausgeben.

    Automatische Sitzungen, Übergaben und eingefügte Absätze gehen
    nach --rejected, doppelte Texte zählen einmal. Vorhandene Dateien
    werden nie überschrieben.
    Abschlusszeile auf stderr: Zahl und Zeichen je Klasse, Rohsumme.
    """
    try:
        require_new_files(output, rejected)
        corpus = read_utterances(directory)
        write_new_files(
            (to_jsonl(corpus.utterances), output),
            (to_jsonl(corpus.rejected), rejected),
        )
    except (OutputExistsError, UtteranceError, SnapshotError) as exc:
        fail(str(exc), code=1)
    except OSError as exc:
        fail(f"Ausgabe nicht schreibbar ({type(exc).__name__})", code=1)
    typer.echo(summary_line(corpus), err=True)
