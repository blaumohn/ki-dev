"""Ops des Ablaufs trennung (ki-dev-ablauf-urq.13): Ein- und Ausgabe.

``write_template`` schreibt die Markiervorlage, wenn sie fehlt, und
gibt die Markierung (Arbeitsordner von abflachung, Vorlage, Zeichen)
an ``measure_split`` weiter. ``measure_split`` liest Bestand,
Abschnitte und markierte Vorlage und schreibt den Bericht M1. Vor
jedem Lesen prüfen beide, dass das eigene workdir weder der
Arbeitsordner von abflachung ist noch darin liegt: dessen
Review-Rolle darf ihn lesen, das Gold darf sie nie sehen.
"""

from __future__ import annotations

import json
from pathlib import Path

from .contract import (
    MESSAGE,
    SEGMENT,
    ContractError,
    check,
    check_lines,
)
from .files import DATA, MESSAGES, read_jsonl, write_file
from .gold_contract import (
    GOLD,
    MARKERS,
    MARKING,
    MEASURE_PARAMS,
    REPORT,
    TEMPLATE_PARAMS,
    check_markers,
)
from .gold_template import read_gold, template_text
from .measure import measure
from .segments import check_unique_ids


def write_template(ctx):
    """Vorlage schreiben, wenn sie fehlt; eine vorhandene bleibt
    byte-gleich (Start nach dem Markieren oder einer Korrektur)."""
    try:
        check(TEMPLATE_PARAMS, dict(ctx.params), "params.template")
        marking = {
            name: ctx.params[name]
            for name in ("abflachung", "vorlage", *MARKERS)
        }
        check_markers(marking, "params.template")
        _check_workdir(ctx.workdir, marking, marking["vorlage"])
        path = ctx.workdir / marking["vorlage"]
        if path.exists():
            return {"event": "present", "markierung": marking}
        text = template_text(_messages(ctx.workdir, marking), marking)
    except ContractError as exc:
        # Die Ausgabe nennt markierung bei jedem Ereignis.
        return _invalid(str(exc)) | {"markierung": None}
    write_file(path, text)
    return {"event": "written", "markierung": marking}


def measure_split(ctx):
    """Bericht M1 aus markierter Vorlage und Abschnitten; ohne
    gültige Vorlage entsteht kein Bericht."""
    try:
        check(MEASURE_PARAMS, dict(ctx.params), "params.measure")
        marking = ctx.inputs["markierung"]
        check(MARKING, marking, "markierung")
        _check_workdir(ctx.workdir, marking, ctx.params["bericht"])
        messages = _messages(ctx.workdir, marking)
        gold = read_gold(
            _read_text(ctx.workdir / marking["vorlage"]),
            Path(marking["vorlage"]).name,
            messages,
            marking,
        )
        check_lines(GOLD, gold, "gold")
        source = (
            _abflachung(ctx.workdir, marking) / ctx.params["abschnitte"]
        )
        segments = read_jsonl(source)
        check_lines(SEGMENT, segments, source.name)
        report = measure(
            messages, gold, segments, ctx.params, source.name
        )
        check(REPORT, report, ctx.params["bericht"])
    except ContractError as exc:
        return _invalid(str(exc))
    write_file(
        ctx.workdir / ctx.params["bericht"],
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
    )
    return "reported"


def _check_workdir(workdir: Path, marking: dict, *written: str) -> None:
    """workdir und die geschriebenen Dateien liegen außerhalb des
    Arbeitsordners von abflachung."""
    foreign = _abflachung(workdir, marking).resolve()
    for path in (workdir, *(workdir / name for name in written)):
        resolved = path.resolve()
        if resolved == foreign or resolved.is_relative_to(foreign):
            raise ContractError(
                "workdir: liegt im Arbeitsordner von abflachung"
            )


def _abflachung(workdir: Path, marking: dict) -> Path:
    return workdir / marking["abflachung"]


def _messages(workdir: Path, marking: dict) -> list:
    messages = read_jsonl(
        _abflachung(workdir, marking) / DATA / MESSAGES
    )
    check_lines(MESSAGE, messages, MESSAGES)
    check_unique_ids(messages, MESSAGES)
    return messages


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ContractError(
            f"{path.name}: {type(exc).__name__}"
        ) from None


def _invalid(meldung: str) -> dict:
    return {"event": "invalid", "meldung": meldung}
