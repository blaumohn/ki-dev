"""Der Profilvertrag gilt auch für die ausführbaren Beispiele."""

import re
from pathlib import Path

import pytest

from ki_dev.runner.profile import ProfileError, load_profile

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = (
    "readme-scripts/4-rollen.sh",
    "readme-scripts/en/4-rollen.sh",
)
HEREDOC = re.compile(
    r"^cat >\.ki-dev/profiles/default\.toml <<'EOF'\n(.*?)^EOF$",
    re.MULTILINE | re.DOTALL,
)


def _profile(path):
    matches = HEREDOC.findall((ROOT / path).read_text(encoding="utf-8"))
    assert len(matches) == 1
    return matches[0]


@pytest.mark.parametrize("script", EXAMPLES)
def test_example_profile_loads(script, tmp_path):
    content = _profile(script)
    path = tmp_path / "profile.toml"
    path.write_text(content, encoding="utf-8")
    profile = load_profile(path)
    assert profile.limits["flow"]["changes_rounds"] == 2
    assert profile.limits["run"]["max_agent_calls"] == 10


def test_old_limits_layout_is_rejected(tmp_path):
    content = _profile(EXAMPLES[0]).replace(
        "[flow_limits]\nchanges_rounds = 2",
        "[limits]\nchanges_rounds = 2",
    ).replace("[limits]\nmax_agent_calls", "max_agent_calls")
    path = tmp_path / "profile.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ProfileError, match=r"limits\.changes_rounds"):
        load_profile(path)


@pytest.mark.parametrize("script", EXAMPLES)
def test_example_names_preflight_parallel_only_as_comment(
    script, tmp_path
):
    content = _profile(script)
    lines = [line for line in content.splitlines()
             if "[preflight]" in line]
    assert len(lines) == 1
    assert lines[0].lstrip().startswith("#")
    assert "parallel = N" in lines[0]
    path = tmp_path / "profile.toml"
    path.write_text(content, encoding="utf-8")
    assert load_profile(path).preflight_parallel == 1
