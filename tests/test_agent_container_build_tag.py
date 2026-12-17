"""build mit neuem Tag aus geänderten Bauquellen, ohne Umhängen."""

from __future__ import annotations

from ki_dev.agent_image_sources import source_image_tag
from tests.agent_container_fakes import fake_python
from tests.test_agent_container import sandbox as sandbox  # noqa: F401

DERIVED = {"KI_DEV_AGENT_IMAGE": ""}


def changed_sources(sandbox):
    """Alter und neuer Tag; der alte liegt mit dem neuen im Docker."""
    fake_python(sandbox, sandbox.repo / ".venv/bin/python", "FROM=venv")
    old = source_image_tag(sandbox.repo)
    (sandbox.repo / "docker/agent/Dockerfile").write_text(
        "FROM scratch\nLABEL neu=1\n"
    )
    new = source_image_tag(sandbox.repo)
    assert new != old
    (sandbox.log / "image-ls").write_text(f"{old}\n{new}\n")
    return old, new


def tagged(args):
    return [args[i + 1] for i, arg in enumerate(args) if arg == "-t"]


def test_build_loads_new_tag_and_removes_unused_old_one(sandbox):
    old, new = changed_sources(sandbox)
    sandbox.run("build", env=DERIVED)
    assert tagged(sandbox.logged("args")) == [new]
    calls = sandbox.logged("image-calls")
    assert not [call for call in calls if call.startswith("image tag")]
    touching_old = [call for call in calls if old in call]
    assert touching_old == [f"image rm {old}"]


def test_old_tag_in_use_keeps_its_image(sandbox):
    old, new = changed_sources(sandbox)
    (sandbox.log / "image-rm-exit").write_text("1")
    _, _, stderr = sandbox.run("build", env=DERIVED)
    assert tagged(sandbox.logged("args")) == [new]
    calls = sandbox.logged("image-calls")
    # Nur der verweigerte Löschversuch berührt den alten Tag.
    touching_old = [call for call in calls if old in call]
    assert touching_old == [f"image rm {old}"]
    assert not [call for call in calls if call.startswith("image tag")]
    assert f"altes Agent-Image {old} nicht entfernt" in stderr
