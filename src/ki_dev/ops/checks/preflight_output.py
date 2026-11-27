"""Bereinigung und Formatierung der Vorlaufberichte."""

from __future__ import annotations

import shlex

from ki_dev.process_text import bounded, clean

from .preflight_config import CommandResult, PreflightReport

# Ausgabegrenzen je Befehl: Ein Fehlschlag behält Anfang und Ende der
# Ausgabe, ein Erfolg nur die letzte Zeile (z. B. eine Testzusammen-
# fassung).
_MAX_FAILURE_DETAIL_CHARS = 1200
_MAX_SUCCESS_DETAIL_CHARS = 200
# name kommt aus der Projektkonfiguration, nicht aus Prozessausgabe,
# unterliegt im Bericht aber derselben Begrenzungs-/Bereinigungspflicht
# wie bounded_detail (kein voller Log, keine Steuerzeichen/ANSI-Codes
# im Agentenkontext). Beide Ausgabewege -- Prüfartefakt und
# Terminalausgabe -- verwenden dafür ``report_name``. argv selbst ist
# nicht in der Länge begrenzt: Das Prüfartefakt enthält sie vollständig,
# Übergabe und Reparaturbefund zeigen sie einzeilig gekürzt und
# verweisen einmal auf das Artefakt (``artifact_line``).
_MAX_ARGV_DISPLAY_CHARS = 100
# Steht nie gekürzt neben argv, damit eine Abwahl per --preflight-args
# auch bei gekürzter argv sichtbar bleibt.
ADDED_MARKER = "[ergänzt per --preflight-args]"


def _exit_detail(returncode: int, output: str) -> str:
    text = clean(output).strip()
    if returncode == 0:
        lines = text.splitlines()
        last = lines[-1] if lines else ""
        omitted = len(text) - len(last)
        detail = bounded(last, _MAX_SUCCESS_DETAIL_CHARS)
        marker = f" [{omitted} Zeichen Ausgabe ausgelassen]"
        return detail + (marker if omitted else "")
    return f"exit={returncode}\n" + bounded(
        text, _MAX_FAILURE_DETAIL_CHARS
    )


def report_name(name: str) -> str:
    """Name für den Bericht bereinigen und begrenzen.

    Gemeinsam für Prüfartefakt und Terminalausgabe, damit beide
    Ausgabewege dieselbe Aufbereitung verwenden.
    """
    return bounded(clean(name), _MAX_SUCCESS_DETAIL_CHARS)


def format_command_result(item: CommandResult) -> str:
    """Eine Zeile je Befehl: Name, Status, gekürztes Detail, argv.

    Gemeinsam für die Erfolgsübergabe (Baustein ``report`` in
    ``ki_dev.ops.context.blocks``) und den Reparaturbefund bei
    Fehlschlag genutzt, damit beide Pfade
    dieselben Angaben (einschließlich ausgelassener Befehle und der
    tatsächlichen argv) zeigen. name stammt aus der Konfiguration,
    nicht aus Prozessausgabe, wird über ``report_name`` aber ebenso
    bereinigt und begrenzt wie bounded_detail: kein voller Log, keine
    Steuerzeichen/ANSI-Codes im Agentenkontext; das Prüfartefakt
    verwendet dieselbe Aufbereitung. argv ist frei von CR/LF/NUL (siehe
    ``_command``) und wird nicht maskiert; ``shlex.join`` hält die
    Argumentgrenzen eindeutig. Lange argv werden sichtbar gekürzt
    (``…(+N)…``); vollständig stehen sie im Prüfartefakt, auf das
    ``artifact_line`` einmal je Ausgabe verweist.
    """
    name = report_name(item.name)
    argv_text = bounded(
        shlex.join(item.argv), _MAX_ARGV_DISPLAY_CHARS, inline=True
    )
    parts = [f"- {name}: {item.status.upper()}"]
    if item.bounded_detail:
        parts.append(item.bounded_detail)
    parts.append(f"[argv={argv_text}]")
    if item.added:
        parts.append(ADDED_MARKER)
    return " ".join(parts)


def artifact_line(report: PreflightReport) -> str:
    """Einziger Verweis je Ausgabe auf den vollständigen Bericht."""
    return f"Vollständig: {report.artifact}"
