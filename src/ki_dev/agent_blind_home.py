"""Blindes Home für eine Rolle ohne Arbeitsordner (``--empty-workdir``).

scripts/agent-container bindet die Anmeldeordner des Hosts (.claude,
.codex, .gemini) weiter ein, damit Token-Erneuerungen beim Host
ankommen. Dieses Modul gibt zwei Dateien für den Start aus:

- ``overlay AUTH_ROOT``: eine Compose-Überlagerung (JSON ist gültiges
  YAML), die in den Anmeldeordnern jeden vorhandenen Eintrag außerhalb
  einer Positivliste von Anmelde- und Konfigurationsdateien verdeckt,
  Ordner mit tmpfs, alles andere mit einem Bind von /dev/null. Eine
  Positivliste statt einer Liste von Verlaufsorten, weil diese je
  CLI-Version wechseln; nur vorhandene Pfade, damit Docker im
  Anmelde-Home nichts anlegt.
- ``claude-state SRC``: die Claude-Zustandsdatei ohne Verlauf je
  Projekt (``projects``, ``githubRepoPaths``).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

from jsonschema import Draft202012Validator

CONTAINER_HOME = "/home/agent"
# Anmelde- und Konfigurationsdateien, die der Container sieht.
KEEP = {
    ".claude": frozenset({".credentials.json", "settings.json"}),
    ".codex": frozenset({
        "auth.json", "auth.json.lock", "auth.lock", "config.toml",
        "version.json", "installation_id",
    }),
    ".gemini": frozenset({
        "oauth_creds.json", "google_accounts.json", "settings.json",
        "installation_id",
    }),
}
# compose.yaml verdeckt diese Ordner schon mit tmpfs; ein zweiter Mount
# auf dasselbe Ziel ließe den Start scheitern.
MASKED_BY_COMPOSE = {
    ".claude": frozenset({"rules"}),
    ".codex": frozenset({"rules"}),
}
TMPFS_OPTIONS = "rw,nosuid,nodev,mode=1777"
HISTORY_KEYS = ("projects", "githubRepoPaths")
_STATE_VALIDATOR = Draft202012Validator({"type": "object"})


class BlindHomeError(Exception):
    """Eingabe, die sich nicht sicher verdecken oder kürzen lässt."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ki_dev.agent_blind_home",
        description="Gibt die Überlagerung des blinden Homes oder die "
        "gekürzte Claude-Zustandsdatei aus.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    overlay = commands.add_parser("overlay")
    overlay.add_argument("auth_root", type=Path)
    state = commands.add_parser("claude-state")
    state.add_argument("source", type=Path)
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "overlay":
            result = blind_overlay(read_entries(arguments.auth_root))
        else:
            result = without_history(read_state(arguments.source))
    except BlindHomeError as exc:
        print(f"agent-container: {exc}", file=sys.stderr)
        return 2
    json.dump(result, sys.stdout, indent=2)
    print()
    return 0


def read_entries(auth_root: Path) -> dict[str, list[tuple[str, bool]]]:
    """(Name, ist Ordner) je Eintrag der Anmeldeordner; Symlinks zählen
    nicht als Ordner. Lesefehler verhindern den Start."""
    entries = {}
    for folder in KEEP:
        with os.scandir(auth_root / folder) as found:
            entries[folder] = sorted(
                (entry.name, entry.is_dir(follow_symlinks=False))
                for entry in found
            )
    return entries


def blind_overlay(
    entries: Mapping[str, Iterable[tuple[str, bool]]],
) -> dict:
    """Compose-Überlagerung, die jeden Eintrag außerhalb von KEEP und
    MASKED_BY_COMPOSE verdeckt."""
    tmpfs = []
    volumes = []
    for folder, names in entries.items():
        spared = KEEP[folder] | MASKED_BY_COMPOSE.get(
            folder, frozenset()
        )
        for name, is_dir in names:
            if name in spared:
                continue
            target = compose_literal(
                f"{CONTAINER_HOME}/{folder}/{name}"
            )
            if is_dir:
                tmpfs.append(f"{tmpfs_target(target)}:{TMPFS_OPTIONS}")
            else:
                volumes.append(null_bind(target))
    return {"services": {"agent": {"tmpfs": tmpfs, "volumes": volumes}}}


def compose_literal(text: str) -> str:
    """Text, den Compose unverändert übernimmt: Der Launcher startet mit
    Interpolation, ein ``$`` im Namen wäre sonst eine Variable."""
    return text.replace("$", "$$")


def tmpfs_target(target: str) -> str:
    """Ziel für die Kurzform PFAD:OPTIONEN; ein Doppelpunkt im Pfad
    ließe sie falsch zerlegen."""
    if ":" in target:
        raise BlindHomeError(
            "Ordner mit Doppelpunkt im Namen nicht verdeckbar: "
            f"{target}"
        )
    return target


def null_bind(target: str) -> dict:
    return {
        "type": "bind",
        "source": "/dev/null",
        "target": target,
        "bind": {"create_host_path": False},
    }


def read_state(source: Path) -> dict:
    """Zustandsdatei als Objekt; Meldungen nennen nur den Pfad, nie den
    Inhalt (er trägt Kontodaten)."""
    try:
        state = json.loads(source.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise BlindHomeError(
            f"Claude-Zustandsdatei ist kein gültiges JSON: {source}"
        ) from None
    if not _STATE_VALIDATOR.is_valid(state):
        raise BlindHomeError(
            f"Claude-Zustandsdatei ist kein JSON-Objekt: {source}"
        )
    return state


def without_history(state: dict) -> dict:
    return {
        key: value for key, value in state.items()
        if key not in HISTORY_KEYS
    }


if __name__ == "__main__":
    sys.exit(main())
