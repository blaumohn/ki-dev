"""Prozesswahl aus der Container-Tabelle des Profils."""

from collections.abc import Mapping
from pathlib import Path

from ki_dev.adapter.executors import ContainerProcess, default_launcher
from ki_dev.runtime_version import RuntimeVersionError
from ki_dev.tool_versions import image_tag

IMAGE_VARIABLE = "KI_DEV_AGENT_IMAGE"


def agent_image(values: Mapping, environ: Mapping[str, str]) -> str:
    """Image des Laufs: Profil, sonst Variable, sonst Standard-Tag.

    Eine leere Variable gilt wie im Launcher (``${VAR:-…}``) als nicht
    gesetzt.
    """
    if "image" in values:
        return values["image"]
    return environ.get(IMAGE_VARIABLE) or image_tag()


def container_process(
    values: dict | None, image: str | None
) -> ContainerProcess | None:
    """Launcher vor dem ersten Aufruf prüfen; ohne Tabelle lokal."""
    if values is None:
        return None
    if image is None:
        raise ValueError("container: Image fehlt")
    launcher = (
        Path(values["launcher"]).expanduser()
        if "launcher" in values
        else installed_launcher()
    )
    if not launcher.is_file():
        raise ValueError(
            f"container.launcher: {launcher} fehlt; make setup-runtime "
            "installiert ihn"
        )
    references = tuple(
        Path(value) for value in values.get("references", [])
    )
    for index, reference in enumerate(references):
        if not reference.is_dir():
            raise ValueError(
                f"container.references.{index}: "
                "vorhandener Ordner erforderlich"
            )
    return ContainerProcess(launcher, image, references=references)


def installed_launcher() -> Path:
    """Standard-Launcher; ungültiger Marker wird zum Profilfehler."""
    try:
        return default_launcher()
    except RuntimeVersionError as error:
        raise ValueError(f"container.launcher: {error}") from None
