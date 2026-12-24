"""Roh-Sitzungen des Hosts im Modus ``--workdir``: lesen ja, ändern
nein, die eigene Sitzung bleibt schreibbar.

scripts/agent-container bindet die Anmeldeordner ``.claude`` und
``.codex`` des Hosts schreibbar ein; darin liegen die Roh-Sitzungen
aller Aufrufe. Dieses Modul gibt eine Compose-Überlagerung (JSON ist
gültiges YAML) mit verschachtelten Binds aus:

- ``AUTH_ROOT/.claude/projects`` und ``AUTH_ROOT/.codex/sessions``
  nur lesend an ihren Zielen unter ``/home/agent``;
- darüber schreibbar nur ``projects/<kodierter WORKDIR>``, der Ordner,
  in den die Claude-CLI die Sitzung dieses Aufrufs schreibt. Die Leser
  auf dem Host und ``--resume`` finden sie so am gewohnten Hostpfad.

Fremde Sitzungen im schreibbaren Teilbaum (Claude-Sitzungen mit
demselben Arbeitsordner) bleiben schreibbar. Fehlt eine Wurzel, gibt
es für sie keinen Mount. Mit ``--writable-sources`` gibt das Modul
statt der Überlagerung die Hostordner der schreibbaren Binds aus, je
Zeile einen; der Launcher legt sie vor dem Start an, weil Docker in
einem nur lesend gebundenen Ordner keinen Mountpunkt anlegen kann.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Iterable, Set
from dataclasses import dataclass
from pathlib import Path

from ki_dev.agent_blind_home import CONTAINER_HOME, compose_literal

CLAUDE_PROJECTS = ".claude/projects"
CODEX_SESSIONS = ".codex/sessions"
SESSION_ROOTS = (CLAUDE_PROJECTS, CODEX_SESSIONS)
_NOT_ALNUM = re.compile(r"[^A-Za-z0-9]")


class SessionMountError(Exception):
    """Eingabe, für die sich keine sichere Überlagerung angeben
    lässt."""


@dataclass(frozen=True)
class SessionBind:
    source: Path
    target: str
    read_only: bool


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ki_dev.agent_session_mounts",
        description="Gibt die Überlagerung für nur lesende "
        "Roh-Sitzungen mit schreibbarer eigener Sitzung aus.",
    )
    parser.add_argument("--writable-sources", action="store_true")
    parser.add_argument("auth_root", type=Path)
    parser.add_argument("workdir")
    arguments = parser.parse_args(argv)
    try:
        workdir = valid_workdir(arguments.workdir)
        binds = session_binds(
            arguments.auth_root, workdir,
            present_roots(arguments.auth_root),
        )
    except SessionMountError as exc:
        print(f"agent-container: {exc}", file=sys.stderr)
        return 2
    if arguments.writable_sources:
        for bind in binds:
            if not bind.read_only:
                print(bind.source)
        return 0
    json.dump(session_overlay(binds), sys.stdout, indent=2)
    print()
    return 0


def valid_workdir(workdir: str) -> str:
    """Absoluter, normalisierter Pfad, wie ihn der Launcher mit
    ``pwd -P`` übergibt; nur dann trifft die Kodierung den Ordner der
    CLI."""
    normalized = os.path.normpath(workdir)
    if not workdir.startswith("/") or normalized != workdir:
        raise SessionMountError(
            f"Arbeitsordner ist kein absoluter, normalisierter Pfad: "
            f"{workdir}"
        )
    return workdir


def present_roots(auth_root: Path) -> frozenset[str]:
    """Vorhandene Sitzungswurzeln; eine Wurzel, die kein Ordner ist,
    verhindert den Start."""
    present = set()
    for root in SESSION_ROOTS:
        path = auth_root / root
        if not path.exists():
            continue
        if not path.is_dir():
            raise SessionMountError(
                f"Sitzungswurzel ist kein Ordner: {path}"
            )
        present.add(root)
    return frozenset(present)


def session_binds(
    auth_root: Path, workdir: str, present: Set[str],
) -> list[SessionBind]:
    """Nur lesende Binds der vorhandenen Wurzeln, darüber schreibbar der
    Projektordner des Arbeitsordners."""
    binds = [
        SessionBind(auth_root / root, f"{CONTAINER_HOME}/{root}", True)
        for root in SESSION_ROOTS if root in present
    ]
    if CLAUDE_PROJECTS in present:
        project = claude_project_name(workdir)
        binds.append(SessionBind(
            auth_root / CLAUDE_PROJECTS / project,
            f"{CONTAINER_HOME}/{CLAUDE_PROJECTS}/{project}",
            False,
        ))
    return binds


def claude_project_name(workdir: str) -> str:
    """Ordnername der Claude-CLI für einen Arbeitsordner: jedes Zeichen
    außer [A-Za-z0-9] wird zu ``-``."""
    return _NOT_ALNUM.sub("-", workdir)


def session_overlay(binds: Iterable[SessionBind]) -> dict:
    return {"services": {"agent": {"volumes": [
        compose_bind(bind) for bind in binds
    ]}}}


def compose_bind(bind: SessionBind) -> dict:
    volume = {
        "type": "bind",
        "source": compose_literal(str(bind.source)),
        "target": compose_literal(bind.target),
        "bind": {"create_host_path": False},
    }
    if bind.read_only:
        volume["read_only"] = True
    return volume


if __name__ == "__main__":
    sys.exit(main())
