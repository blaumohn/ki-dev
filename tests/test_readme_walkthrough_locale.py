import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).parents[1]


@pytest.mark.parametrize("revision", [False, True])
def test_root_names_use_byte_order(tmp_path, revision):
    config = tmp_path / "config/ki-dev/readme-walkthrough"
    config.parent.mkdir(parents=True)
    config.write_text(f"ausgabe = {tmp_path / 'output'}\n")
    env = os.environ | {
        "LANG": "de_AT.UTF-8",
        "LC_ALL": "de_AT.UTF-8",
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
    }
    args = [str(REPO / "scripts/readme-walkthrough"), "prepare"]
    if revision:
        args += ["--readme", "HEAD"]
    result = subprocess.run(
        args, cwd=tmp_path, env=env, capture_output=True, text=True,
        check=True, timeout=10,
    )
    roots = (Path(result.stdout.strip()) / "techlead/root.txt")
    names = roots.read_bytes().splitlines()
    assert b"LICENSE" in names
    assert b"compose.fresh.yaml" in names
    assert names == sorted(set(names))
