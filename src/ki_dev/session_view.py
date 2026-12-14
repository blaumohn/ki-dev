"""Anzeige normalisierter Transkripte: Rich-Renderables und Markdown.

Reine Umwandlung ohne Ein-/Ausgabe; Rohsitzung und Snapshot kommen
ueber denselben Vertrag (``SessionTranscript``) hierher.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from rich import box
from rich.console import Group, RenderableType
from rich.markdown import Markdown
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from ki_dev.adapter.executors.claude_model_usage import MISSING_KEY
from ki_dev.adapter.executors.session_catalog import SessionRef
from ki_dev.adapter.executors.session_transcript import (
    ModelUse,
    SessionTranscript,
    TranscriptMessage,
)

_ROLE_LABELS = {"user": "Mensch", "assistant": "Agent"}
PREVIEW_CHARS = 60


@dataclass(frozen=True)
class ListEntry:
    """Eine Zeile der Liste: gelesenes Transkript oder Prüfcodes."""

    ref: SessionRef
    transcript: SessionTranscript | None
    problems: tuple[str, ...] = ()


def heading(transcript: SessionTranscript, title: str | None) -> str:
    return (
        title or f"{transcript.agent}-Sitzung {transcript.session_id}"
    )


def subtitle(transcript: SessionTranscript) -> str:
    """Anbieter, Sitzung und Zeit; fehlende Zeiten als ``—``."""
    started = transcript.started_at or "—"
    last = transcript.last_activity_at or "—"
    return (
        f"{transcript.agent} · {transcript.session_id} · "
        f"Beginn {started} · zuletzt {last} · "
        f"{len(transcript.messages)} Beiträge"
    )


def model_usage_line(
    transcript: SessionTranscript, recorded: bool
) -> str:
    """Antwortende Modelle; unterscheidet fehlende, nicht erfasste und
    vorhandene Angabe (``recorded``: Kopf nennt ``model_usage``)."""
    line = f"Modelle: {_model_usage_text(transcript, recorded)}"
    missing = transcript.diagnostics.get(MISSING_KEY, 0)
    if missing > 0:
        line += f" · {missing} Zeilen ohne Modellangabe"
    return line


def _model_usage_text(
    transcript: SessionTranscript, recorded: bool
) -> str:
    usage = transcript.model_usage
    if not recorded:
        return "Angabe fehlt (älterer Snapshot)"
    if usage is None:
        return "vom Anbieter nicht erfasst"
    if not usage:
        return "keine Modellantwort"
    return ", ".join(_model_use_text(use) for use in usage)


def _model_use_text(use: ModelUse) -> str:
    effort = use.effort if use.effort is not None else "Stärke fehlt"
    return f"{use.model} {effort} ×{use.responses}"


def transcript_renderable(
    transcript: SessionTranscript,
    title: str | None,
    model_usage_recorded: bool,
) -> RenderableType:
    """Kopf einmal, danach Rolle und Markdown je Beitrag."""
    parts: list[RenderableType] = [
        Text(heading(transcript, title), style="bold"),
        Text(subtitle(transcript), style="dim"),
        Text(
            model_usage_line(transcript, model_usage_recorded),
            style="dim",
        ),
    ]
    for message in transcript.messages:
        parts.append(Text())
        parts.append(message_renderable(message))
    return Group(*parts)


def message_renderable(message: TranscriptMessage) -> RenderableType:
    """Ein Beitrag: Rolle als Linie, Text als Markdown (auch für die
    Live-Ansicht eines laufenden Turns)."""
    return Group(
        Rule(Text(_message_label(message)), align="left"),
        Markdown(message.text, code_theme="ansi_dark"),
    )


def transcript_markdown(
    transcript: SessionTranscript,
    title: str | None,
    model_usage_recorded: bool,
) -> str:
    """Derselbe Inhalt als Markdown; Beitragstexte unverändert."""
    blocks = [
        f"# {heading(transcript, title)}",
        f"_{subtitle(transcript)}_",
        f"_{model_usage_line(transcript, model_usage_recorded)}_",
    ]
    for message in transcript.messages:
        blocks.append(f"## {_message_label(message)}")
        blocks.append(message.text)
    return "\n\n".join(blocks) + "\n"


def _message_label(message: TranscriptMessage) -> str:
    role = _ROLE_LABELS.get(message.role, message.role)
    stamp = f" · {message.timestamp}" if message.timestamp else ""
    return f"{message.position} {role}{stamp}"


def listing_renderable(entries: Sequence[ListEntry]) -> Table:
    """Nummerierte Liste: Anbieter, Zeit, ID und Vorschau je Sitzung."""
    table = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False)
    table.add_column("Nr", justify="right", style="bold")
    table.add_column("Sitzung", no_wrap=True)
    table.add_column("Vorschau", overflow="fold")
    for number, entry in enumerate(entries, 1):
        table.add_row(
            str(number),
            _session_cell(entry),
            _preview_cell(entry),
        )
    return table


def _session_cell(entry: ListEntry) -> Text:
    """Anbieter und letzte Aktivität, darunter die ganze ID; bei
    Teilen zusätzlich Teilnummer und Projektordner."""
    ref = entry.ref
    cell = Text(f"{ref.agent} · ")
    cell.append(_last_activity(entry.transcript))
    cell.append(f"\n{ref.session_id}", style="dim")
    if ref.part is not None:
        cell.append(f"\nTeil {ref.part} · {ref.project}", style="dim")
    return cell


def _last_activity(transcript: SessionTranscript | None) -> str:
    stamp = transcript.last_activity_at if transcript else None
    if stamp is None:
        return "—"
    local = datetime.fromisoformat(stamp).astimezone()
    return f"{local:%Y-%m-%d %H:%M}"


def _preview_cell(entry: ListEntry) -> Text:
    if entry.transcript is None:
        problems = "; ".join(entry.problems)
        return Text(f"nicht verwendbar: {problems}", style="red")
    cell = Text()
    for role in ("user", "assistant"):
        if cell:
            cell.append("\n")
        cell.append(f"{_ROLE_LABELS[role]}: ", style="dim")
        cell.append(_preview(entry.transcript, role))
    return cell


def _preview(transcript: SessionTranscript, role: str) -> str:
    """Erster Beitrag der Rolle, einzeilig und gekürzt."""
    for message in transcript.messages:
        if message.role == role:
            flat = " ".join(message.text.split())
            if len(flat) <= PREVIEW_CHARS:
                return flat
            return flat[: PREVIEW_CHARS - 1] + "…"
    return "—"
