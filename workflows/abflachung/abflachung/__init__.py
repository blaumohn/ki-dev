"""Paket abflachung (ki-dev-ablauf-urq.12): Ops mit Ein- und Ausgabe.

``build_inventory`` liest einen Snapshot und schreibt den Bestand,
``split_segments`` liest den Bestand und schreibt Abschnitte und
Bericht. ``build_state`` prüft und wendet die Deltas an und schreibt
``stand.json`` und ``stand.md``. Alle schreiben erst nach voller
Prüfung; ein verletzter Vertrag ergibt ``invalid`` mit einer Meldung
aus Dateiname, Zeile, Feldpfad oder Kennung, nie mit Nachrichtentext.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from pathlib import Path

from ki_dev.session_snapshot import SnapshotError, read_snapshot
from ki_dev.utterances import UtteranceError, id_prefix

from .apply import apply_deltas
from .contract import (
    INVENTORY_PARAMS,
    MESSAGE,
    REPORT,
    SEGMENT,
    SEGMENTS_PARAMS,
    ContractError,
    check,
    check_lines,
)
from .render import render_stand
from .segments import build_segments, check_unique_ids
from .state_contract import STAND, STATE_PARAMS

DATA = "daten"
MESSAGES = "nachrichten.jsonl"
SEGMENTS = "abschnitte.jsonl"
REPORT_FILE = "bericht.json"
STAND_FILE = "stand.json"
STAND_TEXT = "stand.md"


def build_inventory(ctx):
    """Alle Nachrichten beider Rollen mit unverändertem Text."""
    try:
        check(INVENTORY_PARAMS, dict(ctx.params), "params.inventory")
        records = _snapshot_records(
            ctx.workdir / ctx.params["snapshot"]
        )
        check_lines(MESSAGE, records, MESSAGES)
    except ContractError as exc:
        return _invalid(str(exc))
    _write(ctx.workdir / DATA / MESSAGES, _jsonl(records))
    return "inventoried"


def split_segments(ctx):
    """Abschnitte der Menschnachrichten und Bericht."""
    try:
        check(SEGMENTS_PARAMS, dict(ctx.params), "params.segments")
        messages = _read_jsonl(ctx.workdir / DATA / MESSAGES)
        check_lines(MESSAGE, messages, MESSAGES)
        check_unique_ids(messages, MESSAGES)
        segments, report = build_segments(messages, ctx.params)
        check_lines(SEGMENT, segments, SEGMENTS)
        check(REPORT, report, REPORT_FILE)
    except ContractError as exc:
        return _invalid(str(exc))
    _write(ctx.workdir / DATA / SEGMENTS, _jsonl(segments))
    _write(
        ctx.workdir / DATA / REPORT_FILE,
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
    )
    return "segmented"


def build_state(ctx):
    """Stand aus den Deltas; die Deltadateien werden nur gelesen."""
    try:
        check(STATE_PARAMS, dict(ctx.params), "params.state")
        deltas = _read_deltas(ctx.workdir, ctx.params["deltas"])
        messages = _read_jsonl(ctx.workdir / DATA / MESSAGES)
        check_lines(MESSAGE, messages, MESSAGES)
        segments = _read_jsonl(ctx.workdir / DATA / SEGMENTS)
        check_lines(SEGMENT, segments, SEGMENTS)
        stand = apply_deltas(deltas, segments, messages)
        check(STAND, stand, STAND_FILE)
    except ContractError as exc:
        return _invalid(str(exc))
    text = render_stand(
        stand, messages, segments, [delta for _, delta in deltas]
    )
    _write(
        ctx.workdir / DATA / STAND_FILE,
        json.dumps(stand, ensure_ascii=False, indent=2) + "\n",
    )
    _write(ctx.workdir / DATA / STAND_TEXT, text)
    return "applied"


def _read_deltas(
    workdir: Path, pattern: str
) -> list[tuple[str, object]]:
    """Deltadateien nach ``pattern`` relativ zu ``workdir``; kein
    Treffer ist ein Fehler, kein leerer Stand."""
    paths = sorted(
        path for path in workdir.glob(pattern) if path.is_file()
    )
    if not paths:
        raise ContractError("params.state.deltas: keine Deltadatei")
    deltas = []
    for path in paths:
        name = path.relative_to(workdir).as_posix()
        try:
            deltas.append((name, json.loads(path.read_text("utf-8"))))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise ContractError(
                f"{name}: {type(exc).__name__}"
            ) from None
    return deltas


def _snapshot_records(path: Path) -> list[dict]:
    """Nachrichten des Snapshots mit Kennung ``Präfix#position``."""
    try:
        transcript = read_snapshot(path).transcript
        prefix = id_prefix(path, transcript.session_id)
    except (SnapshotError, UtteranceError) as exc:
        raise ContractError(
            f"{path.name}: {type(exc).__name__}"
        ) from None
    return [
        {
            "kennung": f"{prefix}#{message.position}",
            "rolle": message.role,
            "position": message.position,
            "zeit": message.timestamp,
            "text": message.text,
        }
        for message in transcript.messages
    ]


def _read_jsonl(path: Path) -> list:
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ContractError(
            f"{path.name}: {type(exc).__name__}"
        ) from None
    # Nur an \n trennen: splitlines trennt auch an U+2028 im Text.
    lines = content.removesuffix("\n").split("\n") if content else []
    records = []
    for number, line in enumerate(lines, start=1):
        try:
            records.append(json.loads(line))
        except ValueError:
            raise ContractError(
                f"{path.name}: Zeile {number}: kein JSON"
            ) from None
    return records


def _invalid(meldung: str) -> dict:
    return {"event": "invalid", "meldung": meldung}


def _jsonl(records: Iterable[dict]) -> str:
    return "".join(
        json.dumps(record, ensure_ascii=False) + "\n"
        for record in records
    )


def _write(path: Path, content: str) -> None:
    """Über eine Nachbardatei ersetzen, damit keine halbe Datei
    stehen bleibt."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(content, encoding="utf-8")
    os.replace(partial, path)
