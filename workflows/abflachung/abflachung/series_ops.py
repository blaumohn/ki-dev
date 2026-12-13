"""Ops der Phase series (Muster reihe) mit Ein- und Ausgabe.

``take_message`` wählt die nächste Paketdatei ohne Ergebnis und gibt
der Abflachungsrolle den Stand-Ausschnitt aus den Deltas älterer
Nachrichten; den Ausgangsstand schreibt es nach ``daten/ausgang/``
unter dem Namen der Paketdatei. ``check_package`` übersetzt die
Antwort mit ``resolve_answer`` und prüft das Delta gegen den Stand
davor, ``publish_delta`` schreibt es an den Ergebnispfad des Musters.
``discard_from`` verwirft genannte und alle späteren Ergebnisse, weil
spätere Deltas auf Kennungen der verworfenen zeigen können.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from jsonschema import Draft202012Validator

from ki_dev.flow_ops.reihe import package_paths, result_path
from ki_dev.run_store import replace_json

from .answer_contract import resolve_answer
from .apply import apply_deltas
from .contract import MESSAGE, SEGMENT, check, check_lines
from .delta_check import check_delta
from .excerpt import stand_excerpt
from .files import (
    DATA,
    MESSAGES,
    SEGMENTS,
    STARTS,
    UNITS,
    read_jsonl,
    write_file,
)
from .package_text import package_name
from .state_contract import Finding
from .units import previous_agent
from .units_contract import UNIT

_COUNT = {"type": "integer", "minimum": 1}
TAKE_PARAMS = Draft202012Validator(
    {
        "type": "object",
        "required": ["pakete", "versuche", "inline_chars"],
        "properties": {
            "pakete": {"type": "string", "pattern": r"\S"},
            "versuche": _COUNT,
            "inline_chars": _COUNT,
        },
    }
)


class Series(NamedTuple):
    """Bestand, Abschnitte und Einheiten aus ``daten/``."""

    messages: list
    segments: list
    units: list


def take_message(ctx):
    """Nächstes Paket ohne Ergebnis mit Pakettext und
    Stand-Ausschnitt."""
    check(TAKE_PARAMS, dict(ctx.params), "params.take")
    packages = package_paths(ctx.workdir, ctx.params["pakete"])
    current = next(
        (
            package
            for package in packages
            if package not in ctx.inputs["skipped"]
            and not result_path(ctx.workdir, package).is_file()
        ),
        None,
    )
    if current is None:
        return {
            "event": "exhausted",
            "package": None,
            "assignment": None,
            "package_text": None,
            "assignment_text": None,
            "attempt_limit": ctx.params["versuche"],
            "packages": packages,
        }
    series = read_series(ctx.workdir)
    message = message_of(current, series.messages)
    limit = ctx.params["inline_chars"]
    package_text = _limited(
        current,
        "Paketdatei",
        (ctx.workdir / current).read_text(encoding="utf-8"),
        limit,
    )
    excerpt = _limited(
        current,
        "Stand-Ausschnitt",
        stand_excerpt(
            stand_before(ctx.workdir, current, series),
            message["kennung"],
        ),
        limit,
    )
    assignment = Path(DATA, STARTS, Path(current).name).as_posix()
    write_file(ctx.workdir / assignment, excerpt)
    return {
        "event": "selected",
        "package": current,
        "assignment": assignment,
        "package_text": package_text,
        "assignment_text": excerpt,
        "attempt_limit": ctx.params["versuche"],
        "packages": [],
    }


def check_package(ctx):
    """Antwort übersetzen und das Delta gegen den Stand davor prüfen;
    die Meldung nennt Operationsindex und Feldpfad, nie Text."""
    package = ctx.inputs["package"]
    series = read_series(ctx.workdir)
    delta, findings = _resolved(package, ctx.inputs["answer"], series)
    if not findings:
        findings = check_delta(
            stand_before(ctx.workdir, package, series),
            series.segments,
            series.messages,
            delta,
        )
    if findings:
        return {
            "event": "rejected",
            "meldung": "; ".join(f.describe() for f in findings),
        }
    return "passed"


def publish_delta(ctx):
    """Geprüftes Delta mit Codepunkt-Stellen an den Ergebnispfad."""
    package = ctx.inputs["package"]
    delta, findings = _resolved(
        package, ctx.inputs["answer"], read_series(ctx.workdir)
    )
    if findings:
        raise ValueError(f"{package}: Antwort ungeprüft veröffentlicht")
    replace_json(result_path(ctx.workdir, package), delta)
    return "published"


def discard_from(ctx):
    """Genannte und alle in Pfadordnung späteren Ergebnisse löschen;
    wiederholbar, weil fehlende Ergebnisse übergangen werden."""
    named = [
        result_path(ctx.workdir, item["package"])
        for item in ctx.inputs["sample_rejection"]
    ]
    for first in named:
        for path in sorted(first.parent.glob("*.json")):
            if path >= first:
                path.unlink(missing_ok=True)
    return "discarded"


def read_series(workdir: Path) -> Series:
    """Geprüfte Dateien der Phasen inventory, segments und units."""
    data = workdir / DATA
    messages = read_jsonl(data / MESSAGES)
    check_lines(MESSAGE, messages, MESSAGES)
    segments = read_jsonl(data / SEGMENTS)
    check_lines(SEGMENT, segments, SEGMENTS)
    units = read_jsonl(data / UNITS)
    check_lines(UNIT, units, UNITS)
    return Series(messages, segments, units)


def message_of(package: str, messages: Sequence[Mapping]) -> Mapping:
    """Menschnachricht, deren Paketdatei ``package`` ist."""
    name = Path(package).name
    for message in messages:
        if message["rolle"] == "user" and package_name(message) == name:
            return message
    raise ValueError(f"{package}: keine Menschnachricht im Bestand")


def stand_before(workdir: Path, package: str, series: Series) -> dict:
    """Stand aus den Ergebnissen der Pakete älterer Menschnachrichten;
    jüngere Ergebnisse bleiben auch beim Wiederholen außen vor."""
    own = message_of(package, series.messages)
    directory = Path(package).parent
    deltas = []
    for message in series.messages:
        if message["rolle"] != "user" or (
            message["position"] >= own["position"]
        ):
            continue
        path = result_path(
            workdir, str(directory / package_name(message))
        )
        if path.is_file():
            name = path.relative_to(workdir).as_posix()
            deltas.append(
                (name, json.loads(path.read_text(encoding="utf-8")))
            )
    return apply_deltas(deltas, series.segments, series.messages)


def _resolved(
    package: str, answer: object, series: Series
) -> tuple[dict | None, list[Finding]]:
    """Delta zur Antwort; es muss zur Nachricht des Pakets gehören."""
    message = message_of(package, series.messages)
    delta, findings = resolve_answer(
        answer,
        series.units,
        message,
        previous_agent(series.messages, message),
    )
    if not findings and delta["nachricht"] != message["kennung"]:
        return None, [
            Finding(
                None,
                "nachricht",
                delta["nachricht"],
                ": gehört nicht zur Nachricht des Pakets",
            )
        ]
    return delta, findings


def _limited(package: str, what: str, text: str, limit: int) -> str:
    """``text`` bis ``limit`` Zeichen; die Meldung nennt den Text
    nie."""
    if len(text) > limit:
        raise ValueError(
            f"{package}: {what} mit {len(text)} Zeichen über der "
            f"Grenze {limit} (params.take.inline_chars)"
        )
    return text
