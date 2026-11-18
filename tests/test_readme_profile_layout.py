"""Der Profilvertrag gilt auch für die dokumentierten Beispiele."""

import re
from pathlib import Path

import pytest

from ki_dev.runner.profile import ProfileError, load_profile

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = (
    (
        "docs/beispiele/halt-bei-widerspruch.de.md",
        "readme-scripts/4-rollen.sh",
    ),
    (
        "docs/beispiele/halt-bei-widerspruch.en.md",
        "readme-scripts/en/4-rollen.sh",
    ),
)
HEREDOC = re.compile(
    r"^cat >\.ki-dev/profiles/default\.toml <<'EOF'\n(.*?)^EOF$",
    re.MULTILINE | re.DOTALL,
)


def _profile(path):
    matches = HEREDOC.findall((ROOT / path).read_text(encoding="utf-8"))
    assert len(matches) == 1
    return matches[0]


@pytest.mark.parametrize(("readme", "script"), EXAMPLES)
def test_example_loads_and_matches_readme(readme, script, tmp_path):
    content = _profile(script)
    assert _profile(readme) == content
    path = tmp_path / "profile.toml"
    path.write_text(content, encoding="utf-8")
    profile = load_profile(path)
    assert profile.limits["flow"]["changes_rounds"] == 2
    assert profile.limits["run"]["max_agent_calls"] == 10


def test_old_limits_layout_is_rejected(tmp_path):
    content = _profile(EXAMPLES[0][1]).replace(
        "[flow_limits]\nchanges_rounds = 2",
        "[limits]\nchanges_rounds = 2",
    ).replace("[limits]\nmax_agent_calls", "max_agent_calls")
    path = tmp_path / "profile.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ProfileError, match=r"limits\.changes_rounds"):
        load_profile(path)


def test_obsolete_safety_limits_absent():
    paths = [
        *ROOT.glob("README*.md"),
        *(ROOT / "docs/beispiele").glob("halt-bei-widerspruch.*.md"),
        *(ROOT / "readme-scripts").rglob("*"),
    ]
    for path in paths:
        if path.is_file():
            assert "safety_limits" not in path.read_text(
                encoding="utf-8"
            ), path
