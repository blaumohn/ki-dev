"""Prozesswahl aus der Container-Tabelle des Profils."""

from pathlib import Path

from ki_dev.adapter.executors import ContainerProcess, default_launcher


def container_process(values: dict | None) -> ContainerProcess | None:
    """Launcher vor dem ersten Aufruf prüfen; ohne Tabelle lokal."""
    if values is None:
        return None
    launcher = (
        Path(values["launcher"]).expanduser()
        if "launcher" in values
        else default_launcher()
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
    return ContainerProcess(launcher, references=references)
