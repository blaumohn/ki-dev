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
        "1-einrichten", "minimalbeispiel",
    ),
    (
        "en", "README.en.md", "readme-scripts/en",
        "1-set-up", "minimal-example",
    ),
)


@pytest.mark.parametrize(
    ("language", "readme", "scripts", "setup", "minimal"), VARIANTS,
)
def test_example_steps_and_links(
    language, readme, scripts, setup, minimal,
):
    name = f"docs/beispiele/halt-bei-widerspruch.{language}.md"
    text = (ROOT / name).read_text()
    overview = (ROOT / readme).read_text()
    assert f"]({name})" in overview
    assert not re.search(r'(?:\]\(|href=")#[2-7]-', overview)
    assert f"](../../{readme}#{setup})" in text
    assert f"](../../{readme}#{minimal})" in text
    assert f"<!-- readme-script: {scripts}/1-setup.sh -->" in overview
    for script in SCRIPTS:
        marker = f"<!-- readme-script: {scripts}/{script}.sh -->"
        assert text.count(marker) == 1
        assert marker not in overview
        test = script.replace("-", "_")
        assert f'href="../../tests/readme/test_{test}.sh"' in text
    assert "](../ausfuehrer." in text
    assert "](impossiblebench/README.md)" in text
    # Verweise zwischen den Schritten bleiben auf der Beispielseite.
    for fragment in re.findall(r"\]\(#([^)]*)\)", text):
        assert fragment.startswith(("5-", "7-"))


@pytest.mark.parametrize(
    ("language", "readme", "scripts", "setup", "minimal"), VARIANTS,
)
def test_missing_step_across_all_pages_fails(
    tmp_path, language, readme, scripts, setup, minimal,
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
