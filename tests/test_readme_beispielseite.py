"""Die sechs Beispielschritte stehen auf eigenen DE-/EN-Seiten."""

import re
import sys
from pathlib import Path

import pytest
from plumbum import local

from tests.readme_renderer_repo import copy_renderer_repo

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = (
    "3-auftrag", "4-rollen", "5-starten", "9-entscheiden",
    "9-ergebnis", "9-loesbar",
)
VARIANTS = (
    (
        "de", "README.md", "readme-scripts",
        "1-einrichten", "überblick",
    ),
    (
        "en", "README.en.md", "readme-scripts/en",
        "1-set-up", "overview",
    ),
)


@pytest.mark.parametrize(
    ("language", "readme", "scripts", "setup", "overview_anchor"),
    VARIANTS,
)
def test_example_steps_and_links(
    language, readme, scripts, setup, overview_anchor,
):
    name = f"docs/beispiele/halt-bei-widerspruch.{language}.md"
    text = (ROOT / name).read_text()
    overview = (ROOT / readme).read_text()
    assert f"]({name})" in overview
    steps = {"2-beispiel-ohne-agenten", "3-beispiel-mit-agenten"}
    if language == "en":
        steps = {"2-example-without-agents", "3-example-with-agents"}
    assert set(re.findall(
        r'(?:\]\(|href=")#([1-7]-[^)"\s]+)', overview,
    )) == {setup, *steps}
    assert f"](../../{readme}#{setup})" in text
    target = f"halt-bei-widerspruch.{language}.md#{overview_anchor}"
    assert f"]({target})" in text
    assert f"<!-- readme-script: {scripts}/1-setup.sh -->" in overview
    for script in SCRIPTS:
        marker = f"<!-- readme-script: {scripts}/{script}.sh -->"
        assert text.count(marker) == 1
        assert marker not in overview
        test = script.replace("-", "_")
        assert f'href="../../tests/readme/test_{test}.sh"' in text
    title = "Überblick" if language == "de" else "Overview"
    assert text.splitlines()[2] == f"## {title}"
    assert "<!-- readme-halt -->" in text
    assert "<!-- readme-halt -->" not in overview
    assert 'is_newer("1.10.0", "1.9.0")' in text
    assert "shortest_palindrome_with_prefix()" in text
    assert "<!-- zitat: src/ki_dev/flow/patterns/review.toml" in text
    assert "[^impossiblebench]:" in text
    assert "](../ausfuehrer." in text
    assert "](impossiblebench/README.md)" in text
    # Verweise zwischen den Schritten bleiben auf der Beispielseite.
    for fragment in re.findall(r"\]\(#([^)]*)\)", text):
        assert fragment.startswith(("5-", "7-", overview_anchor))


@pytest.mark.parametrize(
    ("language", "readme", "scripts", "setup", "overview_anchor"),
    VARIANTS,
)
def test_missing_step_across_all_pages_fails(
    tmp_path, language, readme, scripts, setup, overview_anchor,
):
    repo = copy_renderer_repo(ROOT, tmp_path)
    page = repo / f"docs/beispiele/halt-bei-widerspruch.{language}.md"
    script = f"{scripts}/3-auftrag.sh"
    block = re.compile(
        rf"^<!-- readme-script: {re.escape(script)} -->\n"
        r".*?^<!-- /readme-script -->$", re.MULTILINE | re.DOTALL,
    )
    page.write_text(block.sub("", page.read_text()))
    code, _, err = local[sys.executable].run(
        args=[repo / "scripts/render-readme.py", "--check"],
        retcode=None, timeout=20,
    )
    assert code == 1
    assert f"kein Block für {script}" in err


@pytest.mark.parametrize(("document", "target"), (
    (
        "docs/vertiefung.de.md",
        "beispiele/halt-bei-widerspruch.de.md#überblick",
    ),
    (
        "docs/vertiefung.en.md",
        "beispiele/halt-bei-widerspruch.en.md#overview",
    ),
    (
        "docs/wirksamkeitsmessung.de.md",
        "beispiele/halt-bei-widerspruch.de.md#überblick",
    ),
    (
        "readme-scripts/8-demo.sh",
        "docs/beispiele/halt-bei-widerspruch.de.md#6-ergebnis-ansehen",
    ),
    (
        "readme-scripts/en/8-demo.sh",
        "docs/beispiele/halt-bei-widerspruch.en.md#6-check-the-result",
    ),
    (
        "docs/vertiefung.de.md",
        "beispiele/halt-bei-widerspruch.de.md#6-ergebnis-ansehen",
    ),
    (
        "docs/vertiefung.de.md",
        "beispiele/halt-bei-widerspruch.de.md#3-profil-speichern",
    ),
    (
        "docs/vertiefung.en.md",
        "beispiele/halt-bei-widerspruch.en.md#6-check-the-result",
    ),
    (
        "docs/vertiefung.en.md",
        "beispiele/halt-bei-widerspruch.en.md#3-save-the-profile",
    ),
    (
        "docs/beispiele/impossiblebench/README.md",
        "../halt-bei-widerspruch.de.md#7-zweiter-auftrag-lösbar",
    ),
    (
        "docs/beispiele/impossiblebench/README.md",
        "../halt-bei-widerspruch.en.md#7-second-task-solvable",
    ),
))
def test_incoming_links_follow_the_moved_steps(document, target):
    text = (ROOT / document).read_text()
    assert f"]({target})" in text
    assert not re.search(r"README(?:\.en)?\.md#[2-7]-", text)


def test_numbered_subsections_become_an_ordered_list():
    """Heißen alle Unterabschnitte „1. …“, „2. …“, zeigt der Inhalt sie
    als nummerierte Liste; die Nummer steht nicht doppelt im Link."""
    text = (ROOT / "README.md").read_text()
    assert (
        "- [Ausprobieren](#ausprobieren)\n"
        "  1. [Einrichten](#1-einrichten)\n"
        "  2. [Beispiel ohne Agenten](#2-beispiel-ohne-agenten)\n"
        "  3. [Beispiel mit Agenten](#3-beispiel-mit-agenten)\n"
    ) in text
    assert "[Auftrag anlegen](#2-auftrag-anlegen)" not in text
    assert "[1. Einrichten]" not in text


@pytest.mark.parametrize("name,heading", (
    ("README.md", "### 3. Beispiel mit Agenten"),
    ("README.en.md", "### 3. Example with agents"),
))
def test_try_it_starts_rounding_after_setup(name, heading):
    text = (ROOT / name).read_text()
    setup = text.index("make setup")
    start = text.index(heading)
    assert setup < start
    commands = re.search(r"```bash\n(.*?)```", text[start:], re.S)
    assert commands.group(1).splitlines() == [
        'eval "$(examples/anlegen.sh rounding clean)"',
        'ki-dev -f implement_recheck start "$BEAD"',
    ]
    assert "`finished`" in text[start:]
    assert "`../app`" in text[start:]
