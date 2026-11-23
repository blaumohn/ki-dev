"""Ein Beispielschritt, der auf allen Seiten fehlt, lässt die
README-Prüfung fehlschlagen."""

import re
import sys
from pathlib import Path

import pytest
from plumbum import local

from tests.readme_renderer_repo import copy_renderer_repo

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("language", "scripts"), (
    ("de", "readme-scripts"), ("en", "readme-scripts/en"),
))
def test_missing_step_across_all_pages_fails(
    tmp_path, language, scripts,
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
