"""Nachgestellte Launcher beantworten die Paketprüfung des Containers.

Die Prüfung läuft vor dem ersten Aufruf je Arbeitsordner; diese Hilfe
meldet die Fassung des laufenden Prozesses und reicht alle übrigen
Aufrufe unverändert an die nachgestellte Funktion weiter.
"""

import json

from ki_dev.adapter.executors import container as container_module
from ki_dev.adapter.executors.container import PACKAGE_PROBE
from ki_dev.adapter.executors.contract import TurnResult, TurnStatus
from ki_dev.package_digest import PACKAGE_DIR, package_digest

CONTAINER_PACKAGE = "/opt/ki-dev/ki_dev"


def is_package_probe(argv):
    return "run" in argv and argv[argv.index("run") + 1:] == list(
        PACKAGE_PROBE
    )


def package_report(path=CONTAINER_PACKAGE, sha256=None):
    return json.dumps({
        "path": path,
        "sha256": sha256 or package_digest(PACKAGE_DIR),
    })


def answer_package_probe(run):
    def launcher(argv, **kwargs):
        if is_package_probe(argv):
            return TurnResult(
                TurnStatus.OK, 0, package_report(), "", tuple(argv),
                0.0, None,
            )
        return run(argv, **kwargs)

    return launcher


def patch_container_run(monkeypatch, run):
    monkeypatch.setattr(
        container_module, "run_cli_turn", answer_package_probe(run)
    )
