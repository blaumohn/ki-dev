"""Git-ignorierte Repo-Parameter aus ``[ignored_files]`` in den Bau.

Ein Ziel-Repo kann Parameter wie ``.ki-dev/config.toml`` nur lokal
und von Git ausgeschlossen führen. Beim Start kopiert ki-dev die im
Profil genannten Pfade aus ``source`` in den Arbeitsordner des Laufs;
alle Leser bleiben bei „relativ zum Arbeitsordner“. Maßgeblich bleibt
die Quelle, die nur gelesen wird; resume kopiert nicht nach.

Alles oder nichts: Quelle, Bau und Git werden in dieser Reihenfolge
für alle Dateien geprüft, bevor die erste Datei geschrieben wird.
"""

from __future__ import annotations

import shutil
import stat
from pathlib import Path, PurePosixPath

from ki_dev.beads_journal.git import GitError, run_git
from ki_dev.runner.profile_params import ProfileError
from ki_dev.runner.profile_roles import TEXT

IGNORED_FILES_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["source", "paths"],
    "properties": {
        "source": TEXT,
        "paths": {
            "type": "array", "items": TEXT,
            "minItems": 1, "uniqueItems": True,
        },
    },
}


class IgnoredFilesError(ValueError):
    """Die Kopie der ignorierten Dateien ist nicht eindeutig möglich."""


def check_paths(paths: list[str]) -> None:
    """Jeder Eintrag liegt relativ ohne ``..`` unter Quelle und Bau."""
    for index, value in enumerate(paths):
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise ProfileError(
                f"ignored_files.paths.{index}: relativ ohne .."
            )


def copy_ignored_files(
    values: dict | None, workdir: Path
) -> tuple[PurePosixPath, ...]:
    """Fehlende Dateien aus ``source`` kopieren; gibt sie relativ
    zurück. Ohne Tabelle bleiben Git und Dateisystem unberührt."""
    if values is None:
        return ()
    workdir = workdir.resolve()
    source = _source_root(Path(values["source"]), workdir)
    planned = _source_files(source, values["paths"], workdir)
    missing = [
        rel for rel, field in planned.items()
        if _target_missing(source, workdir, field, rel)
    ]
    for rel, field in planned.items():
        _check_ignored(workdir, field, rel)
    for rel in missing:
        target = workdir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / rel, target)
    return tuple(missing)


def _source_root(source: Path, workdir: Path) -> Path:
    if not source.is_dir():
        raise IgnoredFilesError("ignored_files.source: kein Ordner")
    source = source.resolve()
    if source == workdir:
        raise IgnoredFilesError("ignored_files.source: ist der Bau")
    return source


def _source_files(
    source: Path, paths: list[str], workdir: Path
) -> dict[PurePosixPath, str]:
    """Geplante Dateien relativ zur Quelle, je mit ihrem Feldpfad."""
    planned: dict[PurePosixPath, str] = {}
    for index, value in enumerate(paths):
        field = f"ignored_files.paths.{index}"
        rel = PurePosixPath(value)
        _check_source_chain(source, field, rel)
        if workdir.is_relative_to(source / rel):
            raise IgnoredFilesError(f"{field}: {rel}: enthält den Bau")
        for item in _tree(source, field, rel):
            planned.setdefault(item, field)
    return planned


def _check_source_chain(
    source: Path, field: str, rel: PurePosixPath
) -> None:
    for depth in range(1, len(rel.parts) + 1):
        part = PurePosixPath(*rel.parts[:depth])
        mode = _mode(source / part)
        if mode is None:
            raise IgnoredFilesError(
                f"{field}: {part}: fehlt in der Quelle"
            )
        if stat.S_ISLNK(mode):
            raise IgnoredFilesError(
                f"{field}: {part}: Symlink in der Quelle"
            )


def _tree(
    source: Path, field: str, rel: PurePosixPath
) -> list[PurePosixPath]:
    """Reguläre Dateien unter ``rel``; Symlinks im Baum sind Fehler."""
    top = source / rel
    if not top.is_dir():
        _check_source_file(source, field, rel)
        return [rel]
    files = []
    for directory, dirs, names in top.walk():
        for name in sorted([*dirs, *names]):
            item = PurePosixPath((directory / name).relative_to(source))
            if (directory / name).is_symlink():
                raise IgnoredFilesError(
                    f"{field}: {item}: Symlink in der Quelle"
                )
            if name in names:
                _check_source_file(source, field, item)
                files.append(item)
    return sorted(files)


def _check_source_file(
    source: Path, field: str, rel: PurePosixPath
) -> None:
    if not stat.S_ISREG(_mode(source / rel)):
        raise IgnoredFilesError(
            f"{field}: {rel}: keine reguläre Datei in der Quelle"
        )


def _target_missing(
    source: Path, workdir: Path, field: str, rel: PurePosixPath
) -> bool:
    """Ziel im Bau prüfen, ohne Symlinks zu folgen; True: kopieren."""
    for depth in range(1, len(rel.parts)):
        part = PurePosixPath(*rel.parts[:depth])
        mode = _mode(workdir / part)
        if mode is None:
            return True
        if stat.S_ISLNK(mode):
            raise IgnoredFilesError(f"{field}: {part}: Symlink im Bau")
        if not stat.S_ISDIR(mode):
            raise IgnoredFilesError(
                f"{field}: {part}: Typkonflikt im Bau"
            )
    mode = _mode(workdir / rel)
    if mode is None:
        return True
    if stat.S_ISLNK(mode):
        raise IgnoredFilesError(f"{field}: {rel}: Symlink im Bau")
    if not stat.S_ISREG(mode):
        raise IgnoredFilesError(f"{field}: {rel}: Typkonflikt im Bau")
    _check_same(source, workdir, field, rel)
    return False


def _check_same(
    source: Path, workdir: Path, field: str, rel: PurePosixPath
) -> None:
    """Vorhandenes Ziel muss der Quelle gleichen; nie ersetzen."""
    original, target = source / rel, workdir / rel
    if original.read_bytes() != target.read_bytes():
        raise IgnoredFilesError(
            f"{field}: {rel}: Inhalt im Bau weicht von der Quelle ab"
        )
    if _executable(original) != _executable(target):
        raise IgnoredFilesError(
            f"{field}: {rel}: Ausführungsbit im Bau weicht von der "
            "Quelle ab"
        )


def _check_ignored(
    workdir: Path, field: str, rel: PurePosixPath
) -> None:
    """Git muss die Datei im Bau ignorieren; versionierte meldet es
    als nicht ignoriert. ``-q`` gilt nur für einen Pfad je Aufruf."""
    try:
        code, _ = run_git(
            workdir, "check-ignore", "-q", "--", str(rel),
            retcode=(0, 1),
        )
    except GitError as exc:
        raise IgnoredFilesError(
            f"ignored_files: Git-Prüfung fehlgeschlagen: {exc}"
        ) from exc
    if code != 0:
        raise IgnoredFilesError(
            f"{field}: {rel}: im Bau nicht von Git ignoriert"
        )


def _mode(path: Path) -> int | None:
    """Modus ohne Symlinks zu folgen; None, wenn nichts dort liegt."""
    try:
        return path.lstat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return None


def _executable(path: Path) -> bool:
    """Wie bei Git zählt nur „ausführbar oder nicht“."""
    return path.stat().st_mode & 0o111 != 0
