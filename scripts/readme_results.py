"""Ergebnisse eines make-readme-check-Laufs als Statuszeile und Ausgabe.

tests/readme/lib.sh schreibt je README-Skript DIR/<Name ohne .sh>.json:
eine JSON-Liste mit einem Eintrag je Parameter (RESULT_SCHEMA). Daraus
entstehen Statustext und Ausgabeblock eines Dokuments, DE und EN.
Der Renderer ergänzt den Testlink. Ein automatisch gesetztes Datum
ergäbe bei jedem Lauf einen Diff; die Frische sichert der pre-push-Hook
(.beads/hooks/pre-push).

Ergebnisse eines Laufs mit echten Agenten (make readme-live) liegen
eingecheckt in LIVE_DIR und gehen dem Containerergebnis desselben
Skripts vor, das dort nur ein Stub sein kann. Ihre Statuszeile ist kein
Prüfergebnis, sondern die Herkunft der gezeigten Ausgabe: Datum, Stand
von ki-dev und Agent je Rolle aus dem Profil des Laufs („Ausgabe vom
27.11.2026 · ki-dev 4c16996+ · worker: claude haiku · …“).
"""

from __future__ import annotations

import html
import json
from pathlib import Path

from jsonschema import Draft202012Validator

LIVE_DIR = Path("docs/beispiele/echtlauf")
FENCE_MARKER = "```"
BASH_FENCE = "```bash"
TEXT_FENCE = "```text"
TEXT = {
    "de": {
        "passed": "Im leeren Container ausgeführt",
        "failed": "Im leeren Container fehlgeschlagen",
        "skipped": "Im leeren Container übersprungen",
        "stub": "Ungeprüft",
        "not_run": "Im letzten Prüflauf nicht ausgeführt",
        "live_passed": "Ausgabe vom {datum}",
        "live_failed": "Mit echten Agenten fehlgeschlagen",
        "container": "Im leeren Container",
        "reason": "grund_de",
    },
    "en": {
        "passed": "Run in an empty container",
        "failed": "Failed in an empty container",
        "skipped": "Skipped in an empty container",
        "stub": "Not checked",
        "not_run": "Not run in the last check",
        "live_passed": "Output of {datum}",
        "live_failed": "Failed with real agents",
        "container": "In an empty container",
        "reason": "grund_en",
    },
}
# Textzeichen in Schriftfarbe statt farbiger Emoji; die früheren
# Zeichen übersetzt status_text.
SYMBOL = {"passed": "✓", "failed": "✗", "skipped": "○", "stub": "○"}
LEGACY_SYMBOL = {"✅": "✓", "❌": "✗", "⏳": "○"}
# Statuszeile als kleine, rechtsbündige Zeile unter dem Block, wie eine
# Bildunterschrift; kein Zitat (``>``), denn sie zitiert nichts. Als
# HTML-Block wertet GitHub darin kein Markdown aus: Links als <a href>.
# ``<small>…</small>`` und ``> …`` sind frühere Formen (status_text).
STATUS_OPEN, STATUS_CLOSE = '<p align="right"><sub>', "</sub></p>"
LEGACY_FRAMES = (("<small>", "</small>"), ("> ", ""))

_TEXT_FIELD = {"type": "string", "pattern": r"\S"}
RESULT_SCHEMA = Draft202012Validator(
    {
        "type": "array",
        "minItems": 1,
        "items": {
            "type": "object",
            "required": ["skript", "parameter", "ergebnis", "datum"],
            "additionalProperties": False,
            "properties": {
                "skript": {"type": "string", "pattern": r"^[^/]+\.sh$"},
                "parameter": {
                    "type": "object",
                    "additionalProperties": _TEXT_FIELD,
                },
                "ergebnis": {"enum": list(SYMBOL)},
                "grund_de": _TEXT_FIELD,
                "grund_en": _TEXT_FIELD,
                "datum": {
                    "type": "string",
                    "pattern": r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$",
                },
                "auszug": {
                    "type": "array",
                    "maxItems": 20,
                    "items": {"type": "string"},
                },
                # Nur make readme-live: Commit von ki-dev, „+“ bei
                # uncommitteten Änderungen; Agent je Rolle des Profils.
                "stand": {
                    "type": "string",
                    "pattern": r"^[0-9a-f]{7,40}\+?$",
                },
                "agenten": {
                    "type": "object",
                    "additionalProperties": _TEXT_FIELD,
                },
            },
            "allOf": [
                {
                    "if": {
                        "properties": {"ergebnis": {"const": "stub"}}
                    },
                    "then": {"required": ["grund_de", "grund_en"]},
                    "else": {
                        "not": {
                            "anyOf": [
                                {"required": ["grund_de"]},
                                {"required": ["grund_en"]},
                            ]
                        }
                    },
                },
                {
                    "if": {
                        "properties": {"ergebnis": {"const": "failed"}}
                    },
                    "then": {"not": {"required": ["auszug"]}},
                },
            ],
        },
    }
)


class UnclosedFenceError(ValueError):
    """Ein Codeblock hat seinen schließenden Zaun verloren."""


def load_results(
    directory: Path, scripts: set[str]
) -> tuple[dict[str, list[dict]], list[str]]:
    """Ergebnisse je Skriptname; ohne Datei fehlt das Skript."""
    results: dict[str, list[dict]] = {}
    problems: list[str] = []
    if not directory.is_dir():
        return results, [f"{directory}: kein Ergebnisverzeichnis"]
    for path in sorted(directory.glob("*.json")):
        script = f"{path.stem}.sh"
        entries, found = read_entries(path, script)
        if script not in scripts:
            found.append(f"{path.name}: kein README-Skript {script}")
        problems += found
        if not found:
            results[script] = entries
    return results, problems


def read_entries(
    path: Path, script: str
) -> tuple[list[dict], list[str]]:
    try:
        entries = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        return [], [f"{path.name}: kein JSON (Zeile {error.lineno})"]
    except (OSError, UnicodeError) as error:
        return [], [f"{path.name}: Laufdaten nicht lesbar: {error}"]
    problems = [
        f"{path.name}: {field_path(error)}: {error.validator}"
        for error in RESULT_SCHEMA.iter_errors(entries)
    ]
    if problems:
        return [], problems
    return entries, entry_problems(path.name, script, entries)


def field_path(error) -> str:
    return "/".join(map(str, error.absolute_path)) or "(Wurzel)"


def entry_problems(
    name: str, script: str, entries: list[dict]
) -> list[str]:
    problems = [
        f"{name}: Eintrag {i}: skript {entry['skript']} statt {script}"
        for i, entry in enumerate(entries)
        if entry["skript"] != script
    ]
    parameters = [entry["parameter"] for entry in entries]
    if any(parameters.count(p) > 1 for p in parameters):
        problems.append(f"{name}: Parameter doppelt")
    return problems


def result_status(
    language: str,
    entries: list[dict] | None,
    *,
    live: bool = False,
) -> str:
    text = TEXT[language]
    result = entries[0]["ergebnis"] if entries else None
    if live and result == "passed":
        return live_origin(language, entries[0])
    if live and result == "failed":
        return f"{SYMBOL[result]} {text['live_failed']}"
    if entries is None:
        return text["not_run"]
    if len(entries) == 1 and not entries[0]["parameter"]:
        return single_status(text, entries[0])
    parts = [parameter_status(text, entry) for entry in entries]
    return f"{text['container']}: " + " · ".join(parts)


def live_origin(language: str, entry: dict) -> str:
    """Herkunft einer aufgenommenen Ausgabe: Datum, Stand, Agenten."""
    day = entry["datum"][:10]
    if language == "de":
        year, month, date = day.split("-")
        day = f"{date}.{month}.{year}"
    parts = [TEXT[language]["live_passed"].format(datum=day)]
    if "stand" in entry:
        parts.append(f"ki-dev {entry['stand']}")
    parts += [
        f"{html.escape(role)}: {html.escape(agent)}"
        for role, agent in entry.get("agenten", {}).items()
    ]
    return " · ".join(parts)


def status_text(line: str) -> str | None:
    """Text einer Statuszeile ohne Rahmen, auch einer früheren Form, mit
    den aktuellen Zeichen; keine Statuszeile: None."""
    frames = ((STATUS_OPEN, STATUS_CLOSE), *LEGACY_FRAMES)
    for opening, closing in frames:
        if line.startswith(opening) and line.endswith(closing):
            text = line[len(opening) : len(line) - len(closing)]
            for old, new in LEGACY_SYMBOL.items():
                text = text.replace(old, new)
            return text
    return None


def framed(text: str) -> str:
    return f"{STATUS_OPEN}{text}{STATUS_CLOSE}"


def single_status(text: dict[str, str], entry: dict) -> str:
    result = entry["ergebnis"]
    status = f"{SYMBOL[result]} {text[result]}"
    if result == "stub":
        status += f": {html.escape(entry[text['reason']])}"
    return status


def parameter_status(text: dict[str, str], entry: dict) -> str:
    """Parameterwert statt Ergebnistext: ``✓ mock``, ``○ claude``."""
    result = entry["ergebnis"]
    label = html.escape(" ".join(entry["parameter"].values()))
    status = f"{SYMBOL[result]} {label}"
    if result == "stub":
        status += f" ({html.escape(entry[text['reason']])})"
    return status


def excerpt(entries: list[dict] | None) -> list[str] | None:
    """Auszug des ersten bestandenen Eintrags; keiner bei failed."""
    if not entries or any(e["ergebnis"] == "failed" for e in entries):
        return None
    passed = (e for e in entries if e["ergebnis"] == "passed")
    return next((e["auszug"] for e in passed if e.get("auszug")), None)


def rendered_status(block: str) -> tuple[str | None, list[str] | None]:
    """Text der Statuszeile und Ausgabe nach dem letzten bash-Block.
    Die Statuszeile steht direkt unter dem bash-Block oder, bei einer
    aufgenommenen Ausgabe, unter deren text-Block (with_status)."""
    lines = block.splitlines()
    close = bash_close_index(lines)
    if close is None:
        return None, None
    text = status_at(lines, close + 1)
    if text is not None:
        return text, text_block_at(lines, close + 3)
    output = text_block_at(lines, close + 1)
    if output is None:
        return None, None
    return status_at(lines, close + 3 + len(output) + 1), output


def status_at(lines: list[str], index: int) -> str | None:
    """Statuszeile nach einer Leerzeile bei index; sonst None."""
    after = lines[index : index + 2]
    if after[:1] != [""] or len(after) != 2:
        return None
    return status_text(after[1])


def with_status(
    body: str, line: str, output: list[str] | None,
    *, below_output: bool = False,
) -> str:
    """Statuszeile und Ausgabe nach dem letzten bash-Block. Mit
    ``below_output`` steht die Zeile unter der Ausgabe: Sie beschreibt
    dann deren Herkunft wie eine Bildunterschrift, nicht das Skript."""
    lines = body.split("\n")
    close = bash_close_index(lines)
    status = ["", line]
    shown = ["", TEXT_FENCE, *output, FENCE_MARKER] if output else []
    below = below_output and output
    block = shown + status if below else status + shown
    return "\n".join(lines[: close + 1] + block + lines[close + 1 :])


def text_block_after_bash(text: str) -> list[str] | None:
    lines = text.splitlines()
    close = bash_close_index(lines)
    return None if close is None else text_block_at(lines, close + 1)


def text_block_at(lines: list[str], index: int) -> list[str] | None:
    """Zeilen eines text-Blocks nach einer Leerzeile bei index."""
    if lines[index : index + 2] != ["", TEXT_FENCE]:
        return None
    opening = index + 1
    return lines[opening + 1 : closing_fence(lines, opening)]


def bash_close_index(lines: list[str]) -> int | None:
    """Index des schließenden Zauns des letzten bash-Blocks."""
    opening = [i for i, line in enumerate(lines) if line == BASH_FENCE]
    if not opening:
        return None
    return closing_fence(lines, opening[-1])


def closing_fence(lines: list[str], opening: int) -> int:
    bash = lines[opening] == BASH_FENCE
    for index in range(opening + 1, len(lines)):
        if lines[index] == FENCE_MARKER:
            return index
        if bash and lines[index] == TEXT_FENCE:
            break
    language = lines[opening].removeprefix(FENCE_MARKER)
    raise UnclosedFenceError(
        f"{language}-Codeblock ohne schließenden Zaun"
    )
