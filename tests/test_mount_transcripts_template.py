"""Standardmount der Transkripte passt zu Image, Ort und Skript."""

from __future__ import annotations

import re
import shlex
from pathlib import Path, PurePosixPath

import yaml

from ki_dev.xdg_paths import (
    CONTAINER_TRANSCRIPTS,
    DATA_DEFAULT,
    TRANSCRIPTS_SUBDIR,
)

ROOT = Path(__file__).parents[1]
AGENT = ROOT / "docker/agent"


def dockerfile() -> str:
    text = (AGENT / "Dockerfile").read_text(encoding="utf-8")
    return text.replace("\\\n", " ")


def target() -> PurePosixPath:
    [home] = re.findall(r"^ENV HOME=(\S+)", dockerfile(), re.MULTILINE)
    return PurePosixPath(home) / DATA_DEFAULT / TRANSCRIPTS_SUBDIR


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_compose_file_binds_the_default_location_read_only():
    compose = yaml.safe_load(read("compose.transcripts.yaml"))
    [volume] = compose["services"]["agent"]["volumes"]
    source = re.fullmatch(r"\$\{(\w+):\?.*\}", volume["source"])
    assert source, volume["source"]
    export = f'export {source.group(1)}="$transcripts"'
    assert export in read("scripts/agent-container")
    assert volume["type"] == "bind"
    assert PurePosixPath(volume["target"]) == target()
    assert volume["read_only"] is True
    assert volume["bind"] == {"create_host_path": False}


def test_container_path_of_the_code_matches_the_mount_target():
    compose = yaml.safe_load(read("compose.transcripts.yaml"))
    [volume] = compose["services"]["agent"]["volumes"]
    assert PurePosixPath(volume["target"]) == CONTAINER_TRANSCRIPTS
    assert target() == CONTAINER_TRANSCRIPTS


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
