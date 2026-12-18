"""Prozesswahl aus der Container-Tabelle des Profils."""

import os
from collections.abc import Mapping
from pathlib import Path

from plumbum import CommandNotFound, local
from plumbum.commands.processes import ProcessTimedOut

from ki_dev.adapter.executors import ContainerProcess, default_launcher
from ki_dev.agent_image_sources import image_tag
from ki_dev.package_digest import PACKAGE_DIR
from ki_dev.process_text import bounded, clean
from ki_dev.runner.profile_roles import TEXT
from ki_dev.runtime_version import RuntimeVersionError

IMAGE_VARIABLE = "KI_DEV_AGENT_IMAGE"
PACKAGE_VARIABLE = "KI_DEV_AGENT_PACKAGE"
MOUNT_CHECK_TIMEOUT_S = 30.0
IMAGE_CHECK_TIMEOUT_S = 30.0
# Exitcodes von ``LAUNCHER check-image``
# (scripts/lib/agent-container-image.sh).
IMAGE_MISSING_EXIT = 4
IMAGE_STALE_EXIT = 5
DOCKER_UNREACHABLE_EXIT = 3
_STDERR_LIMIT = 300

CONTAINER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "launcher": TEXT,
        "references": {"type": "array", "items": TEXT},
        "image": TEXT,
        "mounts": {
            "type": "array",
            "uniqueItems": True,
            "items": {
                "type": "string",
                # Muster des Launchers; \Z statt $, weil jsonschema
                # re.search nutzt und $ dort ein Zeilenende zuließe.
                "pattern": r"^[a-z0-9-]+\Z",
                "$comment": "Name einer Mount-Datei (a-z, 0-9, -)",
            },
        },
    },
}


def start_container(
    values: dict | None, environ: Mapping[str, str]
) -> tuple[str | None, ContainerProcess | None]:
    """Image und Prozess beim Start; Profilfehler vor dem Image-Tag."""
    if values is None:
        return None, None
    launcher_and_references(values)
    image = agent_image(values, environ)
    return image, container_process(values, image)


def agent_image(values: Mapping, environ: Mapping[str, str]) -> str:
    """Image des Laufs: Profil, sonst Variable, sonst Standard-Tag.

    Eine leere Variable gilt wie im Launcher (``${VAR:-…}``) als nicht
    gesetzt.
    """
    if "image" in values:
        return values["image"]
    if environ.get(IMAGE_VARIABLE):
        return environ[IMAGE_VARIABLE]
    try:
        return image_tag()
    except (ValueError, OSError) as error:
        raise ValueError(
            f"container.image: Image-Tag nicht bestimmbar: {error}; "
            f"[container] image im Profil oder {IMAGE_VARIABLE} setzen"
        ) from error


def container_process(
    values: dict | None, image: str | None
) -> ContainerProcess | None:
    """Launcher vor dem ersten Aufruf prüfen; ohne Tabelle lokal."""
    if values is None:
        return None
    if image is None:
        raise ValueError("container: Image fehlt")
    launcher, references = launcher_and_references(values)
    check_image(launcher, image)
    mounts = tuple(values.get("mounts", ()))
    if mounts:
        check_mounts(launcher, image, mounts)
    return ContainerProcess(
        launcher, image, references=references, mounts=mounts
    )


def launcher_and_references(
    values: Mapping,
) -> tuple[Path, tuple[Path, ...]]:
    """Launcher und Referenzordner des Profils, ohne Image prüfbar."""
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
    return launcher, references


def check_image(launcher: Path, image: str) -> None:
    """Fehlendes oder veraltetes Agent-Image vor dem Start melden.

    ``LAUNCHER check-image`` prüft, ob Docker das Image lokal hat, sein
    bd der gepinnten Fassung entspricht und sein Label ``ki-dev.deps``
    den Abhängigkeiten des ki_dev dieses Prozesses (``PACKAGE_DIR``,
    wie der Executor über ``KI_DEV_AGENT_PACKAGE``).
    Nur Exit 4 (Image fehlt),
    Exit 5 (Image veraltet) und Exit 3 (Docker nicht erreichbar) haben
    eine eigene Meldung; jeder andere Exitcode, auch 1 und 2, endet als
    allgemeiner Fehler der Startprüfung.
    """
    timeout_s = IMAGE_CHECK_TIMEOUT_S
    try:
        exit_code, _, stderr = local[str(launcher.absolute())].run(
            args=["check-image"],
            retcode=None,
            timeout=timeout_s,
            cwd=launcher.parent,
            env={
                **os.environ, IMAGE_VARIABLE: image,
                PACKAGE_VARIABLE: str(PACKAGE_DIR),
            },
        )
    except ProcessTimedOut:
        raise ValueError(
            f"container.image: Startprüfung über {timeout_s:g} s"
        ) from None
    except (CommandNotFound, OSError) as error:
        raise ValueError(
            f"container.image: Launcher {launcher} nicht startbar "
            f"({type(error).__name__})"
        ) from None
    if exit_code == 0:
        return
    line = _first_line(stderr)
    if exit_code == IMAGE_MISSING_EXIT:
        raise ValueError(f"container.image: {line}")
    if exit_code == IMAGE_STALE_EXIT:
        raise ValueError(f"container.image: Image veraltet: {line}")
    if exit_code == DOCKER_UNREACHABLE_EXIT:
        raise ValueError(
            f"container.image: Docker nicht erreichbar: {line}"
        )
    raise ValueError(
        f"container.image: Startprüfung endete mit Exit "
        f"{exit_code}: {line}"
    )


def check_mounts(
    launcher: Path, image: str, mounts: tuple[str, ...]
) -> None:
    """Mount-Namen vom Launcher auflösen lassen, vor dem ersten Lauf.

    ``LAUNCHER --mount A … image`` löst die Namen beim Optionsparsen
    auf und endet bei einem unbekannten oder mehrdeutigen Namen mit
    Exit 2. Der Launcher bestimmt sein Repo aus dem eigenen Pfad;
    Arbeitsverzeichnis ist deshalb sein Ordner.
    """
    timeout_s = MOUNT_CHECK_TIMEOUT_S
    arguments = [
        argument for mount in mounts for argument in ("--mount", mount)
    ]
    try:
        exit_code, _, stderr = local[str(launcher.absolute())].run(
            args=[*arguments, "image"],
            retcode=None,
            timeout=timeout_s,
            cwd=launcher.parent,
            env={**os.environ, IMAGE_VARIABLE: image},
        )
    except ProcessTimedOut:
        raise ValueError(
            f"container.mounts: Startprüfung über {timeout_s:g} s"
        ) from None
    except (CommandNotFound, OSError) as error:
        raise ValueError(
            f"container.mounts: Launcher {launcher} nicht startbar "
            f"({type(error).__name__})"
        ) from None
    if exit_code == 0:
        return
    line = _first_line(stderr)
    if exit_code == 2:
        raise ValueError(
            f"container.mounts: Launcher lehnt ab (Exit 2): {line}; "
            "Namen zeigt: agent-container mounts"
        )
    raise ValueError(
        f"container.mounts: Startprüfung endete mit Exit "
        f"{exit_code}: {line}"
    )


def _first_line(stderr: str) -> str:
    """Erste nichtleere Zeile, bereinigt und begrenzt."""
    for line in clean(stderr).splitlines():
        if line.strip():
            return bounded(line.strip(), _STDERR_LIMIT, inline=True)
    return "keine Fehlerausgabe"


def installed_launcher() -> Path:
    """Standard-Launcher; ungültiger Marker wird zum Profilfehler."""
    try:
        return default_launcher()
    except RuntimeVersionError as error:
        raise ValueError(f"container.launcher: {error}") from None
