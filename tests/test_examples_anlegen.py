import json
import os
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples/anlegen.sh"


@pytest.mark.parametrize("example", ["schichten", "abstimmung"])
def test_anlegen(tmp_path: Path, example: str):
    result = subprocess.run(
        [
            "bash", "-e", "-c",
            'unset KI_DEV_FLOW_PATH; eval "$(\"$1\" \"$2\")"; '
            'printf "%s\\n" "$PWD" "$BEAD" "$KI_DEV" '
            '"$KI_DEV_FLOW_PATH"; '
            'bash -c \'printf "%s\\n" "$KI_DEV_FLOW_PATH"\'',
            "bash", str(SCRIPT), example,
        ],
        cwd=ROOT,
        env={
            **os.environ,
            "KI_DEV_BEISPIELE": str(tmp_path / "beispiele"),
            "HOME": str(tmp_path / "home"),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    work, bead, clone, flow_path, child_flow_path = (
        result.stdout.splitlines()
    )
    worktree = Path(work)
    assert worktree.parent.parent == tmp_path / "beispiele"
    assert clone == str(ROOT)
    assert flow_path == str(ROOT / "examples/pakete")
    assert child_flow_path == flow_path
    profile = worktree / ".ki-dev/profiles/default.toml"
    original_profile = ROOT / "examples" / example / "profil.toml"
    assert profile.read_bytes() == original_profile.read_bytes()
    branches = subprocess.run(
        ["git", "branch", "--format=%(refname:short)"],
        cwd=worktree, capture_output=True, text=True, check=True,
    )
    assert set(branches.stdout.splitlines()) == {"main", "work"}
    assert subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=worktree, capture_output=True, text=True, check=True,
    ).stdout.strip() == "work"
    for source in (ROOT / "examples" / example / "repo").iterdir():
        if source.is_file():
            assert (worktree / source.name).read_bytes() == (
                source.read_bytes()
            )
    shown = subprocess.run(
        ["bd", "show", bead, "--json"],
        cwd=worktree, capture_output=True, text=True, check=True,
    )
    issue = json.loads(shown.stdout)[0]
    task_file = ROOT / "examples" / example / "vorgang.toml"
    with task_file.open("rb") as file:
        expected = tomllib.load(file)
    for field in ("title", "description", "design"):
        assert issue[field] == expected[field].strip()
    assert issue["acceptance_criteria"] == (
        expected["acceptance"].strip()
    )
    if example == "schichten":
        assert len(issue["acceptance_criteria"].splitlines()) == 10


def test_default_location_uses_home(tmp_path: Path):
    beads = tmp_path / "home/.beads"
    beads.mkdir(parents=True)
    (beads / "machine-id").write_text("machine\n")
    env = {
        **os.environ,
        "HOME": str(tmp_path / "home"),
        "TMPDIR": str(ROOT),
    }
    env.pop("KI_DEV_BEISPIELE", None)
    env.pop("XDG_CACHE_HOME", None)
    result = subprocess.run(
        [str(SCRIPT), "schichten"], cwd=ROOT, env=env,
        capture_output=True, text=True, check=True,
    )
    work, bead = subprocess.run(
        ["bash", "-c",
         result.stdout + '\nprintf "%s\\n" "$PWD" "$BEAD"'],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    assert Path(work).parent.parent == (
        tmp_path / "home/.cache/ki-dev/beispiele"
    )
    assert (Path(work).parent / "app/.git").is_dir()
    subprocess.run(
        ["bd", "show", bead], cwd=work, env=env,
        capture_output=True, text=True, check=True,
    )


@pytest.mark.parametrize("marker", ["config.yaml", "metadata.json"])
def test_beads_ancestor_is_rejected_without_changes(
    tmp_path: Path, marker: str,
):
    beads = tmp_path / ".beads"
    beads.mkdir()
    config = beads / marker
    config.write_bytes(b"existing: configuration\n")
    basis = tmp_path / "new" / "beispiele"
    result = subprocess.run(
        [str(SCRIPT), "schichten"], cwd=ROOT,
        env={**os.environ, "KI_DEV_BEISPIELE": str(basis),
             "HOME": str(tmp_path / "home")},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert result.stdout == ""
    assert len(result.stderr.splitlines()) == 1
    assert str(tmp_path) in result.stderr
    assert "KI_DEV_BEISPIELE" in result.stderr
    assert config.read_bytes() == b"existing: configuration\n"
    assert not (tmp_path / "new").exists()


def test_unknown_example_fails():
    result = subprocess.run(
        [str(SCRIPT), "unbekannt"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert result.stdout == ""
    assert result.stderr.splitlines() == [
        "Gültige Beispiele: schichten, abstimmung"
    ]
