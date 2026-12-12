"""Manifestangaben des Starts: Profilnachweis und Runtime-Version.

Liest keine Umgebung; der Aufrufer übergibt ``sys.prefix``.
"""

from __future__ import annotations

from ki_dev.runner.profile import Profile
from ki_dev.runtime_version import (
    RuntimeVersionError,
    process_runtime,
    run_runtime_field,
)


def start_manifest(profile: Profile, prefix: str) -> dict:
    """``manifest_extra`` für ``runner.start``.

    Ein ungültiger Marker der eigenen Version wird zum ``ValueError``
    mit Feldpfad, bevor ein Laufordner entsteht.
    """
    try:
        runtime = run_runtime_field(process_runtime(prefix))
    except RuntimeVersionError as error:
        raise ValueError(f"runtime: {error}") from None
    return {
        "profile": {
            "path": str(profile.path), "sha256": profile.sha256,
        },
        "runtime": runtime,
    }
