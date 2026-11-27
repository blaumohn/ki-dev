"""CLI-Prüfung der Autorenzitate im temporären Dateibaum."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

SCRIPT = Path("scripts/autorzitate.py")
CATALOG = Path("docs/zitate.toml")
GERMAN = Path("README.md")
ENGLISH = Path("README.en.md")

FIRST_DE = '- **Prüfung:** „Die Prüfung beginnt.“ (07.10.)\n'
SECOND_DE = '- **Halt:** „Der Lauf hält an.“ (29.02.)\n'
FIRST_EN = '- **Check:** “The check starts.” (07.10.)\n'
SECOND_EN = '- **Pause:** “The run pauses.” (29.02.)\n'
DATA = """\
[[zitat]]
de = "Die Prüfung beginnt."
en = "The check starts."
datum = "07.10.2026"
quelle = "bd:abc1#L1-L2"

[[zitat]]
de = "Der Lauf hält an."
en = "The run pauses."
datum = "29.02.2024"
quelle = "bd:abc2#L3-L3"
"""


@pytest.fixture
def repo(tmp_path):
    (tmp_path / SCRIPT.parent).mkdir()
    (tmp_path / CATALOG.parent).mkdir()
    root = Path(__file__).resolve().parents[1]
    shutil.copyfile(root / SCRIPT, tmp_path / SCRIPT)
    (tmp_path / CATALOG).write_text(DATA, encoding="utf-8")
    (tmp_path / GERMAN).write_text(
        "## Warum\n\n" + FIRST_DE + SECOND_DE, encoding="utf-8",
    )
    (tmp_path / ENGLISH).write_text(
        "## Why\n\n" + FIRST_EN + SECOND_EN, encoding="utf-8",
    )
    return tmp_path


def check(repo):
    with local.cwd(repo):
        return local[sys.executable].run(
            args=[str(SCRIPT)], retcode=None, timeout=10,
        )


def replace(path, before, after):
    content = path.read_text(encoding="utf-8")
    assert before in content
    path.write_text(content.replace(before, after), encoding="utf-8")


def test_both_lists_match_the_catalog(repo):
    assert check(repo) == (0, "", "")


@pytest.mark.parametrize("marker", ("-", "1.", "1)"))
def test_additional_quote_is_reported(repo, marker):
    extra = f'{marker} **Example:** “An extra quote.” (07.10.)\n'
    replace(repo / ENGLISH, SECOND_EN, SECOND_EN + "\n" + extra)
    code, _, stderr = check(repo)
    assert code == 1
    assert "README.en.md: Zeile 6: Zitatwortlaut fehlt" in stderr


def test_changed_wording_is_reported(repo):
    replace(repo / GERMAN, "Die Prüfung beginnt.", "Die Prüfung endet.")
    code, _, stderr = check(repo)
    assert code == 1
    assert "README.md: Zeile 3: Zitatwortlaut fehlt" in stderr


def test_changed_date_is_reported(repo):
    replace(repo / ENGLISH, "(07.10.)", "(08.10.)")
    code, _, stderr = check(repo)
    assert code == 1
    assert (
        "README.en.md: Zeile 3: Datum weicht vom Katalog ab" in stderr
    )


def test_missing_quote_is_reported_when_other_quotes_are_present(repo):
    replace(repo / ENGLISH, SECOND_EN, "")
    code, _, stderr = check(repo)
    assert code == 1
    assert "README.en.md: Katalogzitate fehlen (1)" in stderr


def test_block_quotes_match_the_catalog(repo):
    replace(
        repo / GERMAN, FIRST_DE + SECOND_DE,
        "> „Die Prüfung beginnt.“ (07.10.)\n\n"
        "> „Der Lauf hält an.“ (29.02.)\n",
    )
    replace(
        repo / ENGLISH, FIRST_EN + SECOND_EN,
        "> “The check starts.” (07.10.)\n\n"
        "> “The run pauses.” (29.02.)\n",
    )
    assert check(repo) == (0, "", "")


def test_additional_block_quote_is_reported(repo):
    replace(
        repo / GERMAN, SECOND_DE,
        SECOND_DE + "\n> „Fremdes Zitat.“ (07.10.)\n",
    )
    code, _, stderr = check(repo)
    assert code == 1
    assert "README.md: Zeile 6: Zitatwortlaut fehlt" in stderr


def test_block_quote_without_date_and_commented_out_do_not_count(repo):
    replace(
        repo / GERMAN, SECOND_DE,
        "\n> „Der Lauf hält an.“\n\n"
        "> <!-- „Der Lauf hält an.“ (29.02.) -->\n",
    )
    assert check(repo) == (
        1, "", "README.md: Katalogzitate fehlen (1)\n",
    )


def test_readme_without_quotes_is_reported(repo):
    replace(repo / GERMAN, FIRST_DE + SECOND_DE, FIRST_DE[2:])
    code, _, stderr = check(repo)
    assert code == 1
    assert "README.md: Keine Zitate gefunden" in stderr


def test_commented_out_quotes_do_not_satisfy_catalog(repo):
    visible = FIRST_DE.rstrip("\n") + " <!-- Randnotiz -->\n"
    replace(repo / GERMAN, FIRST_DE, visible)
    replace(repo / GERMAN, SECOND_DE, f"<!--\n{SECOND_DE}-->\n")
    replace(
        repo / ENGLISH, FIRST_EN + SECOND_EN,
        '- **Check:** <!-- “The check starts.” (07.10.) -->\n'
        f"<!--\n{SECOND_EN}-->\n",
    )
    assert check(repo) == (
        1, "",
        "README.md: Katalogzitate fehlen (1)\n"
        "README.en.md: Keine Zitate gefunden\n",
    )


def test_missing_source_reports_only_file_and_field_path(repo):
    replace(repo / CATALOG, 'quelle = "bd:abc1#L1-L2"\n', "")
    assert check(repo) == (
        1, "", "docs/zitate.toml: zitat[0].quelle: Pflichtfeld fehlt\n",
    )


def test_source_without_line_range_is_rejected(repo):
    replace(repo / CATALOG, '"bd:abc2#L3-L3"', '"bd:abc2"')
    assert check(repo) == (
        1, "",
        "docs/zitate.toml: zitat[1].quelle: ungültige Katalogangabe\n",
    )


def test_invalid_calendar_date_is_rejected(repo):
    replace(repo / CATALOG, '"29.02.2024"', '"29.02.2025"')
    assert check(repo) == (
        1, "",
        "docs/zitate.toml: zitat[1].datum: ungültiges Kalenderdatum\n",
    )


def test_reversed_source_line_range_is_rejected(repo):
    replace(repo / CATALOG, '"bd:abc2#L3-L3"', '"bd:abc2#L10-L9"')
    assert check(repo) == (
        1, "",
        "docs/zitate.toml: zitat[1].quelle: "
        "umgekehrter Zeilenbereich\n",
    )


def test_fenced_list_code_and_following_code_block_do_not_count(repo):
    extra = '- **Beispiel:** „Fremdes Zitat.“ (07.10.)\n'
    block = f"\n- Beispiel\n\n  ```text\n  {extra}```\n{SECOND_DE}"
    replace(repo / GERMAN, SECOND_DE, block)
    assert check(repo) == (
        1, "", "README.md: Katalogzitate fehlen (1)\n",
    )


def test_indented_code_block_does_not_count(repo):
    block = f"\n## Beispiel\n\n    {SECOND_DE}"
    replace(repo / GERMAN, SECOND_DE, block)
    assert check(repo) == (
        1, "", "README.md: Katalogzitate fehlen (1)\n",
    )
