"""Mount-Vorlage der Transkripte passt zu Image und Standardort."""

from __future__ import annotations

import re
import shlex
from pathlib import Path, PurePosixPath

import yaml

from ki_dev.xdg_paths import DATA_DEFAULT, TRANSCRIPTS_SUBDIR

AGENT = Path(__file__).parents[1] / "docker/agent"


def dockerfile() -> str:
    text = (AGENT / "Dockerfile").read_text(encoding="utf-8")
    return text.replace("\\\n", " ")


def target() -> PurePosixPath:
    [home] = re.findall(r"^ENV HOME=(\S+)", dockerfile(), re.MULTILINE)
    return PurePosixPath(home) / DATA_DEFAULT / TRANSCRIPTS_SUBDIR


def test_template_binds_the_default_location_read_only():
    text = (AGENT / "mount.transcripts.example.yaml").read_text(
        encoding="utf-8"
    )
    [volume] = yaml.safe_load(text)["services"]["agent"]["volumes"]
    assert volume["type"] == "bind"
    assert PurePosixPath(volume["source"]).is_absolute()
    assert PurePosixPath(volume["target"]) == target()
    assert volume["read_only"] is True
    assert volume["bind"] == {"create_host_path": False}


def test_image_creates_only_the_parent_owned_by_the_agent():
    runs = re.findall(r"^RUN (.*)$", dockerfile(), re.MULTILINE)
    created = {
        run: [PurePosixPath(word) for word in shlex.split(run)]
        for run in runs
        if "mkdir" in run
    }
    parent = target().parent
    [run] = [r for r in created if parent in created[r]]
    assert "chown -R ${AGENT_UID}:${AGENT_GID} /home/agent" in run
    assert not any(target() in words for words in created.values())
