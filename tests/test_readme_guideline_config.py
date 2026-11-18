"""README-Skripte deklarieren die Leitlinien ihrer Wegwerf-Repos."""

import re
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.ops.context.guideline_config import load_guideline_sources

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("language", ["", "en/"])
@pytest.mark.parametrize("script", ["4-rollen.sh", "6-map-step.sh"])
def test_readme_script_writes_repo_config(tmp_path, language, script):
    source = ROOT / "readme-scripts" / language / script
    text = source.read_text()
    block = re.search(
        r"cat >\.ki-dev/config.toml <<'EOF'[^\n]*\n.*?\nEOF",
        text, re.DOTALL,
    )
    assert block is not None
    (tmp_path / ".ki-dev").mkdir()
    with local.cwd(tmp_path):
        local["bash"].run(
            args=["-eu", "-c", block[0]], retcode=0, timeout=10,
        )
    sources = load_guideline_sources(tmp_path)
    if script == "4-rollen.sh":
        assert sources == ()
        suffix = "en.md" if language else "de.md"
        readme = ROOT / f"docs/beispiele/halt-bei-widerspruch.{suffix}"
        assert block[0] in readme.read_text()
    else:
        assert sources == load_guideline_sources(ROOT)
        assert len(sources) == 3
