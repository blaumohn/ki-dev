"""Bauquellen des Agent-Images: Kontext, Tag und Abhängigkeits-Hash.

Das Image enthält keine ki-dev-Quellen, nur deren Abhängigkeiten.
Seine Bauquellen sind die Build-Args aus
``src/ki_dev/tool-versions.json``, die Dateien unter ``docker/agent``
(ohne ``mount.example.yaml``, ``__pycache__`` und ``*.pyc``) und die
Abhängigkeiten aus ``pyproject.toml`` als erzeugte
``requirements.txt``. ``context_entries`` ist die eine Liste dieser
Dateien; Kontextbau, Tag und Abhängigkeits-Hash leiten sich daraus
ab.

Aufruf: ``python -m ki_dev.agent_image_sources tag ROOT`` gibt den Tag
aus; ``python -m ki_dev.agent_image_sources context ROOT DEST`` legt die
Kontext-Einträge im vorhandenen, leeren Verzeichnis DEST ab;
``python -m ki_dev.agent_image_sources deps PACKAGE`` gibt den
Abhängigkeits-Hash des Pakets ki_dev unter PACKAGE aus (Checkout:
``PACKAGE/../../pyproject.toml``, installierte Runtime-Version: deren
abgelegtes ``agent-deps``); ``python -m ki_dev.agent_image_sources
image-tag`` gibt den Tag des laufenden Pakets aus (Checkout: aus dessen
Bauquellen, installierte Runtime-Version: deren abgelegtes
``agent-image``).
"""

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from hashlib import sha256
from pathlib import Path, PurePosixPath

from jsonschema import Draft202012Validator, ValidationError

from ki_dev.runtime_version import (
    MARKER,
    RuntimeVersionError,
    process_runtime,
)
from ki_dev.tool_versions import (
    select_build_args,
    validate_tool_versions,
)

TAG_PREFIX = "ki-dev-agent:v-"
REQUIREMENTS_FILE = "requirements.txt"
_PYPROJECT = "pyproject.toml"
_TOOL_VERSIONS = "src/ki_dev/tool-versions.json"
_AGENT_DIR = "docker/agent"
_DOCKERFILE = f"{_AGENT_DIR}/Dockerfile"
_EXCLUDED_FILES = frozenset({f"{_AGENT_DIR}/mount.example.yaml"})
# Abgelegter Abhängigkeits-Hash einer Runtime-Version (setup-runtime).
AGENT_DEPS_FILE = "agent-deps"
# Abgelegter Agent-Image-Tag einer Runtime-Version (setup-runtime).
AGENT_IMAGE_FILE = "agent-image"
_DIGEST_PATTERN = re.compile(r"[a-f0-9]{64}")
_TAG_PATTERN = re.compile(re.escape(TAG_PREFIX) + r"[a-f0-9]{64}")
# site-packages/ki_dev liegt in VENV/lib/pythonX.Y/site-packages.
_VENV_DEPTH = 3
_USAGE = (
    "Aufruf: python -m ki_dev.agent_image_sources "
    "tag ROOT | context ROOT DEST | deps PACKAGE | image-tag"
)

_REQUIREMENT_LIST = {
    "type": "array",
    "items": {"type": "string", "minLength": 1},
}
_PYPROJECT_VALIDATOR = Draft202012Validator(
    {
        "type": "object",
        "required": ["build-system", "project"],
        "properties": {
            "build-system": {
                "type": "object",
                "required": ["requires"],
                "properties": {"requires": _REQUIREMENT_LIST},
            },
            "project": {
                "type": "object",
                "required": ["dependencies", "optional-dependencies"],
                "properties": {
                    "dependencies": _REQUIREMENT_LIST,
                    "optional-dependencies": {
                        "type": "object",
                        "required": ["test"],
                        "properties": {"test": _REQUIREMENT_LIST},
                    },
                },
            },
        },
    }
)


def main(argv: list[str]) -> int:
    try:
        match argv:
            case ["tag", root]:
                print(source_image_tag(Path(root)))
            case ["context", root, dest]:
                write_context(Path(root), Path(dest))
            case ["deps", package]:
                print(package_dependency_digest(Path(package)))
            case ["image-tag"]:
                print(image_tag())
            case _:
                raise ValueError(_USAGE)
    except ValueError as exc:
        print(f"agent_image_sources: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(
            f"agent_image_sources: {exc.filename}: {exc.strerror}",
            file=sys.stderr,
        )
        return 1
    return 0


def source_image_tag(root: Path) -> str:
    """Tag aus Build-Args und gehashten Kontext-Einträgen."""
    values = _read_tool_versions(root)
    validate_tool_versions(values)
    files = [
        [name, _digest(content)]
        for name, content in context_entries(root)
    ]
    source = {"build_args": select_build_args(values), "files": files}
    encoded = json.dumps(source, sort_keys=True, separators=(",", ":"))
    return TAG_PREFIX + _digest(encoded.encode("utf-8"))


def image_tag() -> str:
    """Agent-Image-Tag des laufenden Pakets ki_dev."""
    return package_image_tag(Path(__file__).resolve().parent)


def package_image_tag(package: Path) -> str:
    """Agent-Image-Tag des Pakets ki_dev unter ``package``.

    Im Checkout aus den Bauquellen zwei Ebenen darüber; ein
    installiertes Paket hat keine Bauquellen, dann gilt
    ``agent-image`` seiner Runtime-Version. Jeder andere Fall ist ein
    Fehler mit Pfad.
    """
    root = package.parent.parent
    if (root / _PYPROJECT).is_file():
        try:
            return source_image_tag(root)
        except ValueError as exc:
            raise ValueError(f"{root}: {exc}") from None
    return _read_runtime_value(
        _runtime_file(package, AGENT_IMAGE_FILE),
        _TAG_PATTERN,
        f"kein Agent-Image-Tag ({TAG_PREFIX} und 64 Zeichen a-f, 0-9)",
    )


def write_context(root: Path, dest: Path) -> None:
    """Legt genau die Kontext-Einträge im leeren Ordner DEST ab."""
    entries = context_entries(root)
    _require_empty_dir(dest)
    for name, content in entries:
        target = dest / name
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        except OSError as exc:
            raise ValueError(
                f"{target}: nicht schreibbar ({exc.strerror})"
            ) from exc


def package_dependency_digest(package: Path) -> str:
    """Abhängigkeits-Hash des Pakets ki_dev unter ``package``.

    Im Checkout aus ``package/../../pyproject.toml``; ein installiertes
    Paket hat kein pyproject.toml, dann gilt ``agent-deps`` seiner
    Runtime-Version. Jeder andere Fall ist ein Fehler mit Pfad.
    """
    root = package.parent.parent
    if (root / _PYPROJECT).is_file():
        try:
            return dependency_digest(
                dependency_requirements(_read_pyproject(root))
            )
        except ValueError as exc:
            raise ValueError(f"{root}: {exc}") from None
    return _read_runtime_value(
        _runtime_file(package, AGENT_DEPS_FILE),
        _DIGEST_PATTERN,
        "kein Abhängigkeits-Hash (64 Zeichen a-f, 0-9)",
    )


def _runtime_file(package: Path, name: str) -> Path:
    """Datei ``name`` der Runtime-Version mit ``package`` im venv."""
    if len(package.parents) <= _VENV_DEPTH:
        raise ValueError(
            f"{package}: weder {_PYPROJECT} zwei Ebenen darüber noch "
            "Paket im venv einer Runtime-Version"
        )
    venv = package.parents[_VENV_DEPTH]
    try:
        runtime = process_runtime(str(venv))
    except RuntimeVersionError as exc:
        raise ValueError(f"{venv.parent}: {exc}") from None
    if runtime is None:
        pyproject = package.parent.parent / _PYPROJECT
        raise ValueError(
            f"{package}: weder {pyproject} noch "
            f"Runtime-Marker {venv.parent / MARKER}"
        )
    return runtime.root / name


def _read_runtime_value(
    path: Path, pattern: re.Pattern[str], mismatch: str
) -> str:
    """Abgelegter Wert ohne Zeilenende; sonst ein Fehler mit Pfad."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValueError(f"{path}: fehlt") from None
    except (OSError, UnicodeError) as exc:
        raise ValueError(
            f"{path}: nicht lesbar ({type(exc).__name__})"
        ) from None
    value = text.removesuffix("\n")
    if not pattern.fullmatch(value):
        raise ValueError(f"{path}: {mismatch}")
    return value


def _require_empty_dir(dest: Path) -> None:
    if not dest.is_dir():
        raise ValueError(f"{dest}: kein vorhandenes Verzeichnis")
    if any(dest.iterdir()):
        raise ValueError(f"{dest}: nicht leer")


def context_entries(root: Path) -> list[tuple[str, bytes]]:
    """Sortierte relative POSIX-Pfade der Bauquellen mit Inhalt."""
    if not (root / _DOCKERFILE).is_file():
        raise ValueError(f"{_DOCKERFILE}: fehlt")
    requirements = dependency_requirements(_read_pyproject(root))
    entries = [
        (name, _read_source(root, name)) for name in _agent_files(root)
    ]
    entries.append(
        (
            REQUIREMENTS_FILE,
            requirements_text(requirements).encode("utf-8"),
        )
    )
    return sorted(entries)


def dependency_requirements(pyproject: dict) -> list[str]:
    """Sortierte Abhängigkeiten: Build-System, Projekt, Extra test."""
    _validate_pyproject(pyproject)
    project = pyproject["project"]
    return sorted(
        {
            *pyproject["build-system"]["requires"],
            *project["dependencies"],
            *project["optional-dependencies"]["test"],
        }
    )


def requirements_text(requirements: list[str]) -> str:
    return "".join(f"{requirement}\n" for requirement in requirements)


def dependency_digest(requirements: list[str]) -> str:
    """sha256-Hex der requirements.txt zu diesen Abhängigkeiten."""
    return _digest(requirements_text(requirements).encode("utf-8"))


def _digest(content: bytes) -> str:
    return sha256(content).hexdigest()


def _read_tool_versions(root: Path) -> object:
    raw = _read_source(root, _TOOL_VERSIONS)
    try:
        return json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError(
            f"{_TOOL_VERSIONS}: kein gültiges JSON"
        ) from exc


def _read_pyproject(root: Path) -> dict:
    raw = _read_source(root, _PYPROJECT)
    try:
        return tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeError) as exc:
        raise ValueError(f"{_PYPROJECT}: kein gültiges TOML") from exc


def _read_source(root: Path, name: str) -> bytes:
    try:
        return (root / name).read_bytes()
    except FileNotFoundError as exc:
        raise ValueError(f"{name}: fehlt") from exc
    except OSError as exc:
        raise ValueError(
            f"{name}: nicht lesbar ({exc.strerror})"
        ) from exc


def _agent_files(root: Path) -> list[str]:
    """Relative Pfade der Bauquellen unter docker/agent."""
    names = []
    for directory, _, files in os.walk(
        root / _AGENT_DIR, onerror=_raise_walk_error
    ):
        for file in files:
            path = Path(directory, file)
            relative = PurePosixPath(path.relative_to(root).as_posix())
            if path.is_file() and not _is_excluded(relative):
                names.append(str(relative))
    return names


def _raise_walk_error(error: OSError) -> None:
    """Unlesbares Verzeichnis bricht ab, statt Dateien auszulassen."""
    raise error


def _is_excluded(relative: PurePosixPath) -> bool:
    return (
        str(relative) in _EXCLUDED_FILES
        or "__pycache__" in relative.parts
        or relative.suffix == ".pyc"
    )


def _validate_pyproject(pyproject: dict) -> None:
    errors = sorted(
        _PYPROJECT_VALIDATOR.iter_errors(pyproject),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    if errors:
        error = errors[0]
        raise ValueError(
            f"{_PYPROJECT}: {_field_path(error)}: {error.validator}"
        )


def _field_path(error: ValidationError) -> str:
    """Punktpfad des Felds, bei required samt fehlendem Schlüssel."""
    parts = [str(part) for part in error.absolute_path]
    if error.validator == "required":
        missing = [
            key
            for key in error.validator_value
            if key not in error.instance
        ]
        parts.append(missing[0])
    return ".".join(parts) or "$"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
