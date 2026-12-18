"""Kommandozeile ``ki-dev flow``: Abläufe zeigen und befragen."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import typer

from ki_dev.flow.consequence import (
    human_questions,
    reviews_without_consequence,
    warning_text,
)
from ki_dev.flow.diagram import render_mermaid
from ki_dev.flow.model import Flow, FlowError, load_flow_file
from ki_dev.flow.package import find_flow

app = typer.Typer(
    help="Abläufe zeigen; NAME wird gesucht wie bei ki-dev -f NAME.",
    no_args_is_help=True,
)

FlowName = Annotated[
    str,
    typer.Argument(help="Ablauf, z. B. implement oder map."),
]


@app.command("show")
def show(
    name: FlowName,
    without_escalations: Annotated[
        bool,
        typer.Option(
            "--without-escalations",
            help="Kanten mit escalation (Grenz- und Schutzhalte) "
            "ausblenden.",
        ),
    ] = False,
) -> None:
    """Ablauf als Mermaid-Zustandsdiagramm ausgeben."""
    flow = _load(name)
    for finding in reviews_without_consequence(flow):
        typer.echo(warning_text(finding), err=True)
    typer.echo(
        render_mermaid(flow, without_escalations=without_escalations),
        nl=False,
    )


@app.command("questions")
def questions(name: FlowName) -> None:
    """Je Rolle und Zustand die erreichbaren Halte beim Menschen."""
    found = human_questions(_load(name))
    for question in found:
        typer.echo(
            f"{question.role}: {question.state} → "
            f"{', '.join(question.targets)}"
        )
    if not found:
        typer.echo("Keine Rolle fragt den Menschen.")


def _load(name: str) -> Flow:
    try:
        return load_flow_file(find_flow(name, Path.cwd(), os.environ))
    except FlowError as exc:
        typer.echo(f"Ablauffehler: {exc}", err=True)
        raise typer.Exit(2) from exc
