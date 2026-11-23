"""Doku, Skripte und Beispiele nennen den entfernten Befehl ``step``
nicht mehr.

Geprüft werden README.md, README.en.md und alle Textdateien unter
``docs/``, ``scripts/``, ``readme-scripts/`` und ``examples/``: kein
``ki-dev step``, kein Aufruf ``ki-dev -f NAME step``, keine Modulpfade
des aufgelösten Pakets und keine Verweise der Formen
``step-uebergaben``, ``step-kontext`` und ``docs/step.``.
Jede geprüfte Datei muss als UTF-8 lesbar sein. Den
Paketnamen setzt der Test zusammen, damit er selbst nicht in der Suche
von ``tests/test_schichten.py`` auftaucht.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
FILES = ("README.md", "README.en.md")
FOLDERS = ("docs", "scripts", "readme-scripts", "examples")
PACKAGE = ("ki_dev", "step")
FORBIDDEN = re.compile(
    r"ki-dev\s+step\b"
    r"|ki-dev\s+-f\s+\S+\s+step\b"
    r"|-f\s+NAME\s+step\b"
    rf"|{re.escape('.'.join(PACKAGE))}\b"
    rf"|{re.escape('/'.join(PACKAGE))}\b"
    r"|step-uebergaben"
    r"|step-kontext"
    r"|docs/step\."
)


def _text_files() -> list[Path]:
    paths = [ROOT / name for name in FILES]
    for folder in FOLDERS:
        paths.extend(
            path for path in sorted((ROOT / folder).rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts
        )
    return paths


def _hits(text: str) -> list[str]:
    return [match[0] for match in FORBIDDEN.finditer(text)]


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        pytest.fail(
            f"{path.relative_to(ROOT)}: nicht als UTF-8 lesbar "
            f"({error.reason})"
        )


@pytest.mark.parametrize(
    "path", _text_files(), ids=lambda p: str(p.relative_to(ROOT))
)
def test_no_step_command_or_path(path):
    assert _hits(_read(path)) == []


@pytest.mark.parametrize(
    "text",
    [
        "ki-dev step local",
        "ki-dev -f map step BEAD map",
        'ki-dev -f map step "$BEAD" map.review',
        "ki-dev -f NAME step",
        f"from {'.'.join(PACKAGE)} import cli",
        f"src/{'/'.join(PACKAGE)}/cli.py",
        "[Übergaben](step-uebergaben.de.md)",
        "[Kontext](step-kontext.de.md)",
        "siehe docs/step.de.md",
    ],
)
def test_detector_reports_step_forms(text):
    assert _hits(text) != []


@pytest.mark.parametrize(
    "text",
    [
        "ki-dev -f map start BEAD",
        "ki-dev -f implement resume RUN --answer ANTWORT_JSON",
        "Schritt für Schritt",
        "ki_dev.deltas.step_delta",
        "worker_step_prepare",
        "`step_delta`",
        "lokale Ablaufdatei",
        "Der Executor `manual` gibt die lokale Übergabe aus.",
        "Die Schleifenvariable heißt `step`.",
    ],
)
def test_detector_accepts_current_forms(text):
    assert _hits(text) == []


def test_undecodable_file_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "tests.test_doku_ohne_step.ROOT", tmp_path,
    )
    path = tmp_path / "kaputt.md"
    path.write_bytes(b"\xff\xfe step")
    with pytest.raises(
        pytest.fail.Exception, match="kaputt.md: nicht als UTF-8"
    ):
        _read(path)
