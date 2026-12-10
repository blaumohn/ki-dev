"""Leitlinienquellen lesen (UTF-8/YAML) und Markdown-Seiten abgleichen.

Ein-/Ausgabegrenze zu ``guidelines``: liest die konfigurierten YAML-
Dateien relativ zur Projektwurzel, ohne Ersatzquelle, und übersetzt
Lese- und Parsefehler in bereinigte Diagnosen ohne Rohinhalte.
"""

from __future__ import annotations

from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path, PurePosixPath

import yaml

from ki_dev.ops.context.guideline_config import (
    CONFIG_FILE,
    load_guideline_sources,
)
from ki_dev.ops.context.guidelines import (
    GuidelineContractError,
    GuidelineDocument,
    GuidelineSource,
    parse_guideline_document,
    render_guideline_documents,
)
from ki_dev.shipped_ref import shipped_name

SHIPPED_GUIDELINES: Traversable = files("ki_dev").joinpath("leitlinien")


class GuidelineSourceError(RuntimeError):
    """Leitlinienquelle fehlt oder ist nicht lesbar."""


def load_guidelines(
    project_root: Path,
) -> tuple[GuidelineDocument, ...]:
    """Konfigurierte Quellen in deklarierter Reihenfolge laden.

    Fehlend/unlesbar: ``GuidelineSourceError``; kein UTF-8, ungültiges
    YAML oder Vertragsverletzung: ``GuidelineContractError``.
    """
    return tuple(
        parse_guideline_document(
            source, _read_yaml(project_root, index, source)
        )
        for index, source in enumerate(
            load_guideline_sources(project_root)
        )
    )


def is_shipped(source: GuidelineSource) -> bool:
    """Ob ki-dev die Quelle ausliefert (``ki_dev:NAME``)."""
    return shipped_name(str(source.path)) is not None


def shipped_resource(source: GuidelineSource) -> Traversable | None:
    """Ausgelieferte Datei der Quelle; ``None``: unbekannter Name."""
    name = shipped_name(str(source.path))
    resource = SHIPPED_GUIDELINES.joinpath(f"{name}.de.yaml")
    return resource if resource.is_file() else None


def _read_yaml(
    project_root: Path, index: int, source: GuidelineSource
) -> object:
    if is_shipped(source):
        raw = _shipped_bytes(index, source)
    else:
        raw = _repo_bytes(project_root, source)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise GuidelineContractError(
            source.path, ("kein gültiges UTF-8",)
        ) from None
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise GuidelineContractError(
            source.path, (_yaml_diagnosis(exc),)
        ) from None


def _repo_bytes(project_root: Path, source: GuidelineSource) -> bytes:
    try:
        return (project_root / source.path).read_bytes()
    except OSError as exc:
        raise GuidelineSourceError(
            f"{source.path}: nicht lesbar ({type(exc).__name__})"
        ) from None


def _shipped_bytes(index: int, source: GuidelineSource) -> bytes:
    """Ein unbekannter Name verletzt den Vertrag der Repo-Parameter."""
    resource = shipped_resource(source)
    if resource is None:
        raise GuidelineContractError(
            PurePosixPath(CONFIG_FILE),
            (f"guidelines.sources[{index}].shipped: "
             "von ki-dev nicht ausgeliefert",),
        )
    return resource.read_bytes()


def _yaml_diagnosis(exc: yaml.YAMLError) -> str:
    """Nur Position; problem/context der Ausnahme enthalten Rohtext."""
    mark = getattr(exc, "problem_mark", None)
    if mark is None:
        return "ungültiges YAML"
    line, column = mark.line + 1, mark.column + 1
    return f"ungültiges YAML (Zeile {line}, Spalte {column})"


def sync_guideline_documents(
    project_root: Path, *, check: bool
) -> tuple[PurePosixPath, ...]:
    """Markdown-Seiten aus den Quellen erzeugen.

    Gibt die abweichenden Seiten zurück; schreibt sie nur ohne
    ``check``.
    """
    rendered = render_guideline_documents(load_guidelines(project_root))
    drift = tuple(
        path
        for path, text in rendered.items()
        if _current(project_root / path) != text
    )
    if not check:
        for path in drift:
            (project_root / path).write_text(
                rendered[path], encoding="utf-8"
            )
    return drift


def _current(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
