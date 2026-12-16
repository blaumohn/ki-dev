"""Bausperre für Runtime- und Image-Bau (fcntl.flock, eine je Nutzer).

Nur Standardbibliothek: ``scripts/setup-runtime.sh`` ruft die Datei vor
``pip install`` direkt auf. Einzige Quelle für Dateiname, Wortlaut und
den Exitcode ``BUSY``.

Die Skripte öffnen die Sperrdatei über ``scripts/lib/build-lock.sh`` auf
fd 9; ``acquire`` setzt flock auf diese geerbte Open-File-Description
und endet. Die Sperre lebt, solange ein Prozess des Baus fd 9 offen
hält.
Der Inhalt der Datei ist nur Auskunft für Menschen.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

BUSY = 3
LOCK_NAME = "build.lock"
KINDS = {"runtime": "Runtime-Bau", "image": "Image-Bau"}
UNREADABLE = "Angaben nicht lesbar"
INFO_LIMIT = 4096


class BuildRunning(Exception):
    """Ein anderer Bau hält die Sperre; ``info`` ist dessen Auskunft."""

    def __init__(self, info: str) -> None:
        super().__init__(info)
        self.info = info


def lock_path(data: Path) -> Path:
    return data / LOCK_NAME


def busy_message(info: str) -> str:
    return f"Bau läuft: {info}"


def acquire(
    fd: int, kind: str, repo: Path, commit: str | None, pid: int
) -> None:
    """Sperre auf der geerbten ``fd`` setzen und die Auskunft schreiben.

    Belegt: ``BuildRunning`` mit der gelesenen Auskunft; die Datei
    bleibt unverändert.
    """
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise BuildRunning(read_info(fd)) from None
    os.ftruncate(fd, 0)
    os.pwrite(fd, describe(kind, repo, commit, pid).encode(), 0)


def describe(
    kind: str, repo: Path, commit: str | None, pid: int
) -> str:
    since = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    parts = [f"{KINDS[kind]} aus {repo}"]
    if commit:
        parts.append(f"Commit {commit}")
    parts += [f"PID {pid}", f"seit {since}"]
    return ", ".join(parts) + "\n"


def read_info(fd: int) -> str:
    """Auskunft einer gehaltenen Sperre.

    Benannter Ersatzpfad: Zwischen flock und Schreiben ist die Datei
    leer; leer oder nicht dekodierbar heißt ``UNREADABLE``, weiter
    belegt.
    """
    try:
        info = os.pread(fd, INFO_LIMIT, 0).decode().strip()
    except UnicodeDecodeError:
        return UNREADABLE
    return info or UNREADABLE


def build_running(data: Path, wait: bool) -> str | None:
    """Auskunft des laufenden Baus oder ``None``, wenn keiner läuft.

    Legt die Sperrdatei nicht an und ändert sie nicht (nur lesend
    geöffnet, geteilte Sperre sofort wieder frei). ``wait`` blockiert
    ohne Zeitgrenze, bis die Sperre frei ist.
    """
    try:
        fd = os.open(lock_path(data), os.O_RDONLY)
    except FileNotFoundError:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            if not wait:
                return read_info(fd)
            fcntl.flock(fd, fcntl.LOCK_SH)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return None
    finally:
        os.close(fd)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.command == "path":
        print(lock_path(args.data))
        return 0
    try:
        acquire(args.fd, args.kind, args.repo, args.commit, args.pid)
    except BuildRunning as running:
        print(busy_message(running.info), file=sys.stderr)
        return BUSY
    return 0


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="build_lock")
    commands = parser.add_subparsers(dest="command", required=True)
    path = commands.add_parser("path", help="Pfad der Sperrdatei")
    path.add_argument("data", type=Path)
    acquire_ = commands.add_parser("acquire", help="Sperre setzen")
    acquire_.add_argument("--fd", type=int, required=True)
    acquire_.add_argument(
        "--kind", choices=sorted(KINDS), required=True
    )
    acquire_.add_argument("--repo", type=Path, required=True)
    acquire_.add_argument("--commit")
    acquire_.add_argument("--pid", type=int, required=True)
    return parser.parse_args(argv)


if __name__ == "__main__":
    sys.exit(main())
