"""Vertrag und Build-Ausgabe der gemeinsamen Versionsquelle."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
from plumbum import local

from ki_dev import tool_versions


def test_image_tag_uses_only_canonical_build_arguments(monkeypatch):
    values = tool_versions.load_tool_versions()
    monkeypatch.setattr(
        tool_versions, "load_tool_versions", lambda: values
    )
    expected = tool_versions.image_tag()
    values = dict(reversed(list(values.items())))
    values["CODEX_LOW_COST_MODEL"] = "other-model"
    assert tool_versions.image_tag() == expected
    for key, value in (
        ("BD_COMMIT", "f" * 40),
        ("BD_REPOSITORY", "https://github.com/other/beads"),
        ("GO_VERSION", "999.0.0"),
    ):
        original = values[key]
        values[key] = value
        assert tool_versions.image_tag() != expected
        values[key] = original


def test_build_arguments_cover_dockerfile_pins():
    root = Path(__file__).resolve().parents[1]
    with local.cwd(root), local.env(PYTHONPATH=str(root / "src")):
        output = (
            local[sys.executable]
            .run(
                args=["-m", "ki_dev.tool_versions"],
                retcode=0,
                timeout=10,
            )[1]
            .splitlines()
        )
    assert output[::2] == ["--build-arg"] * (len(output) // 2)
    arguments = dict(line.split("=", 1) for line in output[1::2])
    assert arguments == tool_versions.build_args()
    assert {"BD_REPOSITORY", "BD_COMMIT"} <= arguments.keys()
    dockerfile = (root / "docker/agent/Dockerfile").read_text()
    declared = set(
        re.findall(r"^ARG ([A-Z][A-Z0-9_]*)", dockerfile, re.M)
    )
    # TARGETARCH wird von BuildKit bereitgestellt und ist kein Pin;
    # AGENT_DEPS berechnet build_image aus dem Checkout.
    non_pins = {"AGENT_UID", "AGENT_GID", "TARGETARCH", "AGENT_DEPS"}
    assert declared - non_pins == set(arguments)
    for key in arguments:
        assert f"ARG {key}\n" in dockerfile
        assert f"${{{key}}}" in dockerfile
    assert (
        "-m ki_dev.tool_versions"
        in (root / "scripts/agent-container").read_text()
    )


@pytest.mark.parametrize(
    "mutation", ["missing", "unknown", "type", "empty"]
)
def test_invalid_manifest_fails(mutation):
    values = tool_versions.load_tool_versions()
    if mutation == "missing":
        del values["CODEX_VERSION"]
    elif mutation == "unknown":
        values["SECRET_EXTRA"] = "sensitive-value"
    elif mutation == "type":
        values["CODEX_VERSION"] = 123
    else:
        values["CODEX_VERSION"] = ""
    with pytest.raises(ValueError) as error:
        tool_versions.validate_tool_versions(values)
    assert "sensitive-value" not in str(error.value)
    assert "SECRET_EXTRA" not in str(error.value)


@pytest.mark.parametrize(
    "key, value",
    [
        ("BD_COMMIT", "a22785e"),
        ("BD_COMMIT", "g" * 40),
        ("BD_REPOSITORY", ""),
        ("BD_REPOSITORY", "https://user:secret@github.com/a/b"),
    ],
)
def test_invalid_beads_source_pin_fails(key, value):
    values = tool_versions.load_tool_versions()
    values[key] = value
    with pytest.raises(ValueError, match=key) as error:
        tool_versions.validate_tool_versions(values)
    assert "secret" not in str(error.value)


@pytest.mark.parametrize("content", [None, "{", json.dumps([])])
def test_missing_or_invalid_resource_fails(
    tmp_path, monkeypatch, content
):
    monkeypatch.setattr(tool_versions, "files", lambda _: tmp_path)
    if content is not None:
        (tmp_path / "tool-versions.json").write_text(content)
    with pytest.raises((FileNotFoundError, ValueError)):
        tool_versions.load_tool_versions()
