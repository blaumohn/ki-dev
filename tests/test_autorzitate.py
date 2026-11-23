"""Zitate des Autors: Wortlaut und Datum kommen aus docs/zitate.toml
(scripts/autorzitate.py), nicht aus dem Test."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "autorzitate", ROOT / "scripts/autorzitate.py"
)
zitate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = zitate
SPEC.loader.exec_module(zitate)

KNOWN = {"Der Mensch ist genau ein Adapter.": "07.10.2026"}
BLOCK = (
    "> „Der Mensch ist genau ein Adapter.“\n"
    ">\n"
    "> — blaumohn, 07.10.2026\n"
)


def check(text: str, inline: bool = False) -> list[str]:
    return zitate.document_problems(text, "de", KNOWN, inline)


def test_documents_quote_the_data_file():
    assert zitate.problems(ROOT) == []


def test_every_entry_has_wording_date_and_confirmation():
    for quote in zitate.load(ROOT):
        assert set(quote) == {"datum", "bestaetigt", "de", "en"}
        assert quote["de"] and quote["en"]
        assert isinstance(quote["bestaetigt"], bool)


def test_known_block_passes():
    assert check(f"Text\n\n{BLOCK}\nText\n") == []


@pytest.mark.parametrize("old,new,message", (
    ("genau ein Adapter", "nur ein Adapter", "Zitat fehlt"),
    ("07.10.2026", "08.10.2026", "Datum 08.10.2026 statt 07.10.2026"),
    (">\n", "", "ohne Form"),
    ("> — blaumohn, 07.10.2026\n", "> — 07.10.2026\n", "ohne Form"),
))
def test_changed_block_is_reported(old, new, message):
    found = check(BLOCK.replace(old, new))
    assert len(found) == 1
    assert message in found[0]


def test_indented_block_in_a_list_is_checked():
    block = "".join(f"  {line}\n" for line in BLOCK.splitlines())
    assert check(f"- Punkt\n\n{block}") == []
    changed = block.replace("genau", "nur")
    assert "Zitat fehlt" in check(f"- Punkt\n\n{changed}")[0]


def test_quote_in_a_code_block_is_not_a_quote():
    assert check(f"```text\n{BLOCK}```\n") == []


def test_table_quote_needs_entry_and_matching_date():
    row = "| 07.10. | „Der Mensch ist genau ein Adapter.“ | Folge |"
    assert check(row, inline=True) == []
    wrong = check(row.replace("07.10.", "09.10."), inline=True)
    assert "Datum 09.10. statt 07.10.2026" in wrong[0]
    missing = check(row.replace("genau", "nur"), inline=True)
    assert "Zitat fehlt" in missing[0]
    # Ohne Tabellenprüfung (README) zählt nur der Block.
    assert check(row.replace("genau", "nur")) == []


def test_short_quoted_term_is_not_a_quote():
    assert check("Der Begriff „Halt“ steht im Ablauf.", True) == []
