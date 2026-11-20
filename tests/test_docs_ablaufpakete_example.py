"""Das Beispiel „Paket mit eigener Operation“ in der Doku ist das
Testpaket ``tests/flow_packages/kurz`` (ki-dev-ablauf-sd2d.15)."""

from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
PACKAGE = ROOT / "tests" / "flow_packages" / "kurz"


@pytest.mark.parametrize("language", ["de", "en"])
@pytest.mark.parametrize(
    ("name", "fence"), [("kurz.py", "python"), ("kurz.toml", "toml")]
)
def test_documented_example_is_the_test_package(language, name, fence):
    doc = (ROOT / "docs" / f"ablaufpakete.{language}.md").read_text(
        encoding="utf-8"
    )
    source = (PACKAGE / name).read_text(encoding="utf-8")
    assert f"```{fence}\n{source}```" in doc
