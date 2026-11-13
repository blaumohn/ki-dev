"""Prozesswahl aus der Container-Tabelle des Profils."""

from pathlib import Path

from ki_dev.adapter.executors import ContainerProcess, default_launcher


def container_process(values: dict | None) -> ContainerProcess | None:
    """Launcher vor dem ersten Aufruf prüfen; ohne Tabelle lokal."""
    if values is None:
        return None
    launcher = (
        Path(values["launcher"]).expanduser()
        if "launcher" in values else default_launcher()
    )
    if not launcher.is_file():
        raise ValueError(
            f"container.launcher: {launcher} fehlt; make setup-runtime "
            "installiert ihn"
        )
    return ContainerProcess(launcher)
