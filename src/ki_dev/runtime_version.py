"""Runtime-Versionen aus ``make setup-runtime``: Kennung und Marker.

Neutral: importiert weder runner, adapter noch flow. Einzige Quelle für
Kennungsmuster und Marker-Schema; ``scripts/setup-runtime.sh`` schreibt
den Marker und schaltet über die Unterbefehle ``write`` und
``activate``. ``make runtime-list`` und ``make runtime-use`` nutzen
``list`` und ``use``; ``scripts/agent-container`` holt DATA für die
Bausperre über ``data-dir``.

Ablage unter DATA: ``versions/ID/{venv,agent-container,runtime.json}``,
der relative Verweis ``current`` auf ``versions/ID`` und die
Umschaltsperre ``versions.lock``: ``activate`` und die Bereinigung
(``ki_dev.runtime_cleanup``) laufen nie gleichzeitig.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shlex
import sys
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from jsonschema import Draft202012Validator

# Kennungsmuster ohne Anker; Quelle für ID_PATTERN und die Suche nach
# Versionspfaden in Befehlszeilen.
ID_BODY = r"[0-9]{8}T[0-9]{12}Z-[0-9a-f]{12}(-dirty)?"
ID_PATTERN = f"^{ID_BODY}$"
MARKER = "runtime.json"
CURRENT = "current"
VERSIONS = "versions"
SWITCH_LOCK = "versions.lock"

MARKER_SCHEMA = Draft202012Validator({
    "type": "object",
    "properties": {
        "id": {"type": "string", "pattern": ID_PATTERN},
        "commit": {"type": "string", "pattern": "^[0-9a-f]{12}$"},
        "dirty": {"type": "boolean"},
    },
    "required": ["id", "commit", "dirty"],
    "additionalProperties": False,
})

# Feld ``runtime`` in ``manifest.json``: Version des Starts oder
# ``null`` für einen Prozess ohne Version. Bei ``null`` greifen die
# Objektregeln nicht; Fehler in ``id`` tragen so ihren Pfad.
RUN_RUNTIME_SCHEMA = Draft202012Validator({
    "type": ["object", "null"],
    "properties": {"id": {"type": "string", "pattern": ID_PATTERN}},
    "required": ["id"],
    "additionalProperties": False,
})


class RuntimeVersionError(Exception):
    """Vorhandener Marker verletzt seinen Vertrag; Meldung mit Feldpfad.
    """


@dataclass(frozen=True)
class Runtime:
    """Fertige Version: Kennung und Versionsordner ``versions/ID``."""

    id: str
    root: Path

    @property
    def launcher(self) -> Path:
        return self.root / "agent-container/scripts/agent-container"


def read_runtime(prefix: Path) -> Runtime | None:
    """Version des venv ``prefix``; ``None`` ohne Version.

    Ohne Marker stammt der Prozess aus keiner Version (``.venv`` aus
    ``make setup``, ``python -m ki_dev.cli``). Der Aufrufer löst
    ``prefix`` vorher auf, sonst hieße der Ordner bei einem Start über
    ``current`` nicht wie die Kennung.
    """
    root = prefix.parent
    try:
        text = (root / MARKER).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise RuntimeVersionError(f"{MARKER}: kein JSON") from None
    validate_marker(data, root.name)
    return Runtime(data["id"], root)


def process_runtime(prefix: str) -> Runtime | None:
    """Version des laufenden Prozesses aus ``sys.prefix`` des Aufrufers.

    ``prefix`` wird aufgelöst, damit ein Start über ``current`` die
    Kennung des Versionsordners liefert. Ein ungültiger Marker bleibt
    ``RuntimeVersionError``.
    """
    return read_runtime(Path(prefix).resolve())


def run_runtime_field(runtime: Runtime | None) -> dict | None:
    """Manifestfeld ``runtime``: ``{"id": ID}`` oder ``None``."""
    field = None if runtime is None else {"id": runtime.id}
    validate_run_runtime(field)
    return field


def recorded_runtime(manifest: Mapping) -> str | None:
    """Runtime-Version eines Laufs aus dem geladenen ``manifest.json``.

    Fehlendes Feld und ``null`` bedeuten gleichermaßen „ohne Version“
    (Altlauf oder Start ohne Version). Ein vorhandener ungültiger Wert
    bleibt ``RuntimeVersionError`` mit Feldpfad.
    """
    field = manifest.get("runtime")
    validate_run_runtime(field)
    return None if field is None else field["id"]


def validate_run_runtime(field: object) -> None:
    """Manifestfeld ``runtime`` prüfen.

    Fehler lauten „manifest.json: runtime…“ wie beim Marker „Datei:
    Feldpfad“, ohne Rohwerte.
    """
    error = first_error(RUN_RUNTIME_SCHEMA, field)
    if error is not None:
        parts = field_parts(error, field, RUN_RUNTIME_SCHEMA.schema)
        path = ".".join(["runtime", *parts])
        raise RuntimeVersionError(f"manifest.json: {path}")


def validate_marker(data: object, name: str) -> None:
    """Schema und Beziehung ``id`` == Name des Versionsordners."""
    error = first_error(MARKER_SCHEMA, data)
    if error is not None:
        path = field_path(error, data)
        raise RuntimeVersionError(f"{MARKER}: {path}")
    if data["id"] != name:
        raise RuntimeVersionError(f"{MARKER}: id")


def first_error(validator: Draft202012Validator, data: object):
    """Erster Schemafehler nach sortiertem Feldpfad oder ``None``."""
    return min(
        validator.iter_errors(data),
        key=lambda item: list(map(str, item.absolute_path)),
        default=None,
    )


def field_path(error, data: object) -> str:
    """Feldpfad eines Schemafehlers, ohne Rohwerte des Markers."""
    parts = field_parts(error, data, MARKER_SCHEMA.schema)
    return ".".join(parts) or "(Wurzel)"


def field_parts(error, data: object, schema: Mapping) -> list[str]:
    """Pfadteile eines Schemafehlers ohne Rohwerte; ``[]``: Wurzel.

    Bei ``required`` und ``additionalProperties`` auf der Wurzel nennt
    der Pfad das fehlende beziehungsweise unbekannte Feld.
    """
    if error.absolute_path:
        return list(map(str, error.absolute_path))
    if error.validator == "required":
        missing = [key for key in schema["required"] if key not in data]
        return [missing[0]]
    if error.validator == "additionalProperties":
        return [sorted(set(data) - set(schema["properties"]))[0]]
    return []


def write_marker(root: Path, commit: str, dirty: bool) -> None:
    """Marker als letzten Bauschritt atomar schreiben; vorher prüfen."""
    data = {"id": root.name, "commit": commit, "dirty": dirty}
    validate_marker(data, root.name)
    handle, temporary = tempfile.mkstemp(
        dir=root, prefix=f".{MARKER}."
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
            stream.write("\n")
        os.replace(temporary, root / MARKER)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def activate(root: Path) -> list[str]:
    """``current`` atomar auf die fertige Version ``root`` setzen.

    Liefert die Ausgabezeilen: die aktive Kennung und, wenn ``current``
    vorher auf eine andere Version zeigte, den Befehl für den Rückfall.
    """
    root = Path(os.path.abspath(root))
    if root.parent.name != VERSIONS:
        raise RuntimeVersionError(f"{root}: nicht unter {VERSIONS}/")
    data = root.parent.parent
    with switch_lock(data):
        runtime = read_runtime(root / "venv")
        if runtime is None:
            raise RuntimeVersionError(f"{root}: {MARKER} fehlt")
        previous = active_version(data / CURRENT)
        replace_symlink(data / CURRENT, f"{VERSIONS}/{runtime.id}")
    lines = [f"Aktiv: {runtime.id}"]
    if previous is not None and previous.name != runtime.id:
        lines.append("Rückfall: " + shlex.join([
            str(previous / "venv/bin/python"),
            "-I", "-m", "ki_dev.runtime_version", "activate",
            str(previous),
        ]))
    return lines


@contextmanager
def switch_lock(data: Path) -> Iterator[None]:
    """Umschaltsperre ``data/versions.lock`` exklusiv und blockierend.

    Umschalten und Bereinigen schließen sich so aus; Bauen braucht die
    Sperre nicht.
    """
    with (data / SWITCH_LOCK).open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def active_version(current: Path) -> Path | None:
    """Versionsordner, auf den ``current`` zeigt; sonst ``None``."""
    if not current.is_symlink():
        if current.exists():
            raise RuntimeVersionError(f"{current}: kein Verweis")
        return None
    target = current.parent / os.readlink(current)
    if target.parent.name != VERSIONS:
        return None
    return current.parent / VERSIONS / target.name


def replace_symlink(path: Path, target: str) -> None:
    """Verweis ``path`` per temporärem Symlink und os.replace setzen."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}")
    temporary.unlink(missing_ok=True)
    os.symlink(target, temporary)
    try:
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def data_dir(environ: Mapping[str, str]) -> Path:
    """DATA wie in ``scripts/setup-runtime.sh``, nur aus ``environ``.

    Nie ``Path.home()``: Das wiche ohne HOME still auf den
    passwd-Eintrag aus.
    """
    xdg = environ.get("XDG_DATA_HOME", "")
    if xdg:
        if not Path(xdg).is_absolute():
            raise RuntimeVersionError(
                "XDG_DATA_HOME muss ein absoluter Pfad sein"
            )
        return Path(xdg) / "ki-dev"
    home = environ.get("HOME", "")
    if not home:
        raise RuntimeVersionError("HOME fehlt")
    if not Path(home).is_absolute():
        raise RuntimeVersionError("HOME muss ein absoluter Pfad sein")
    return Path(home) / ".local/share/ki-dev"


def list_versions(data: Path) -> tuple[list[str], list[str]]:
    """Ausgabe- und Fehlerzeilen der fertigen Versionen unter ``data``.

    Ordner ohne Marker (unfertig oder im Bau) fehlen; ein ungültiger
    Marker erscheint als Fehlerzeile mit Kennung und Feldpfad.
    """
    active = active_version(data / CURRENT)
    active_id = None if active is None else active.name
    lines: list[str] = []
    errors: list[str] = []
    for root in finished_folders(data / VERSIONS):
        try:
            runtime = read_runtime(root / "venv")
        except RuntimeVersionError as error:
            errors.append(f"{root.name}: {error}")
            continue
        mark = "*" if runtime.id == active_id else " "
        lines.append(f"{mark} {runtime.id}")
    if not lines and not errors:
        lines.append(
            "Keine Runtime-Version; make setup-runtime baut eine."
        )
    return lines, errors


def finished_folders(versions: Path) -> list[Path]:
    """Versionsordner mit Marker, nach Kennung sortiert."""
    if not versions.is_dir():
        return []
    return sorted(
        (
            entry for entry in versions.iterdir()
            if entry.is_dir() and (entry / MARKER).exists()
        ),
        key=lambda entry: entry.name,
    )


def use_version(data: Path, version_id: str) -> list[str]:
    """``current`` auf die vorhandene Version ``version_id`` setzen.

    Die Kennung wird vor jedem Pfadaufbau geprüft und nicht in die
    Meldung übernommen; ``current`` ändert nur ``activate``.
    """
    if re.fullmatch(ID_PATTERN, version_id) is None:
        raise RuntimeVersionError("Kennung entspricht nicht dem Muster")
    root = data / VERSIONS / version_id
    if not root.is_dir():
        raise RuntimeVersionError(f"unbekannte Version {version_id}")
    return activate(root)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "write":
            write_marker(args.root, args.commit, args.dirty)
        elif args.command == "activate":
            print("\n".join(activate(args.root)))
        elif args.command == "list":
            return print_list(data_dir(os.environ))
        elif args.command == "data-dir":
            print(data_dir(os.environ))
        else:
            print("\n".join(use_version(data_dir(os.environ), args.id)))
    except RuntimeVersionError as error:
        print(f"runtime_version: {error}", file=sys.stderr)
        return 2
    return 0


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m ki_dev.runtime_version"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("write", help="Marker schreiben")
    write.add_argument("root", type=Path)
    write.add_argument("--commit", required=True)
    write.add_argument("--dirty", action="store_true")
    activate_ = commands.add_parser("activate", help="current umsetzen")
    activate_.add_argument("root", type=Path)
    commands.add_parser("list", help="fertige Versionen, aktive mit *")
    commands.add_parser("data-dir", help="DATA ausgeben")
    use = commands.add_parser("use", help="current auf ID umsetzen")
    use.add_argument("id")
    return parser.parse_args(argv)


def print_list(data: Path) -> int:
    """Liste auf stdout, Fehlerzeilen auf stderr; Exit 2 bei Fehlern."""
    lines, errors = list_versions(data)
    print("\n".join(lines))
    for error in errors:
        print(f"runtime_version: {error}", file=sys.stderr)
    return 2 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
