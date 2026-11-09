"""Quellenverweise prüfen und den Quellenbestand berechnen.

Ein Lauf liefert beides: Verweise in veralteter Form (Exit 1) und die
Kennzahl, welche zitierten Quellen vorhanden sind. Beide stützen sich
auf dieselbe Verweisform. Maßgeblich für die Muster ist die Tabelle
``tool.ki-dev.source_citations`` in ``pyproject.toml``; ein Fehlalarm
wird dort behoben, eine Ausnahmeliste gibt es nicht.

Aufruf: ``python -m ki_dev.source_citations [--json]`` oder
``--sitzung ID`` für den fertigen Verweis auf eine Sitzung.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path

from jsonschema import Draft202012Validator
from plumbum import CommandNotFound, local
from plumbum.commands.processes import (
    ProcessExecutionError,
    ProcessTimedOut,
)

from ki_dev.commit_msg import ISSUE_PREFIX

BD_TIMEOUT_S = 30
TEXT_FIELDS = (
    "title",
    "description",
    "design",
    "acceptance_criteria",
    "notes",
)
SOURCE_TYPE = "quelle"
RULE_HINT = (
    "Regel: docs/arbeitsregeln.de.md, Abschnitt „Quellenverweise“. "
    "Fehlalarm? Dann den Filter in pyproject.toml beheben."
)
_SESSION_ID = re.compile(r"(?<![0-9a-f])[0-9a-f]{8}(?![0-9a-f])")
_TOKEN = (
    r"`?((?:" + re.escape(ISSUE_PREFIX) + r"-)?"
    r"[a-z0-9]+(?:\.\d+)*)(?![…\w-])`?"
)
_CITED_TEXT = re.compile(
    rf"Quellen-Beads?\s+{_TOKEN}"
    rf"((?:(?:,\s+|\s+und\s+){_TOKEN})*)"
)
_CITED_META = re.compile(r"\bbd:([a-z0-9-]+(?:\.\d+)*)")
_LIST_ITEM = re.compile(rf"(?:,\s+|\s+und\s+){_TOKEN}")

_CONFIG_SCHEMA = {
    "type": "object",
    "required": [
        "paths",
        "exclude",
        "transcripts",
        "documents",
        "outdated",
    ],
    "additionalProperties": False,
    "properties": {
        "paths": {"type": "array", "items": {"type": "string"}},
        "exclude": {"type": "array", "items": {"type": "string"}},
        "transcripts": {"type": "string"},
        "documents": {"type": "string"},
        "outdated": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["name", "pattern", "use"],
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "pattern": {"type": "string"},
                    "use": {"type": "string"},
                },
            },
        },
    },
}


@dataclass(frozen=True)
class Rule:
    """Eine veraltete Form und was stattdessen gilt."""

    name: str
    pattern: re.Pattern[str]
    use: str


@dataclass(frozen=True)
class Config:
    """Geprüfter Inhalt der Konfigurationstabelle."""

    paths: tuple[str, ...]
    exclude: tuple[str, ...]
    transcripts: Path
    documents: Path
    rules: tuple[Rule, ...]


@dataclass(frozen=True)
class Finding:
    """Ein Verweis in veralteter Form."""

    place: str
    rule: str
    match: str
    use: str


@dataclass
class Inventory:
    """Kennzahl: zitierte Quellen je Zustand, als Kurz-IDs."""

    present: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    unverifiable: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)

    @property
    def cited(self) -> int:
        """Zitierte Quellen; ungültige Verweise zählen nicht dazu."""
        return (
            len(self.present)
            + len(self.missing)
            + len(self.changed)
            + len(self.unverifiable)
        )


def load_config(root: Path) -> Config:
    """Liest und prüft die Tabelle aus ``pyproject.toml``."""
    with (root / "pyproject.toml").open("rb") as handle:
        tool = tomllib.load(handle)["tool"]["ki-dev"]
    table = tool["source_citations"]
    Draft202012Validator(_CONFIG_SCHEMA).validate(table)
    return Config(
        paths=tuple(table["paths"]),
        exclude=tuple(table["exclude"]),
        transcripts=root / table["transcripts"],
        documents=root / table["documents"],
        rules=tuple(
            Rule(
                rule["name"], re.compile(rule["pattern"]), rule["use"]
            )
            for rule in table["outdated"]
        ),
    )


def short_id(bead_id: str) -> str:
    """Kurz-ID eines Beads aus diesem Projekt."""
    return bead_id.removeprefix(f"{ISSUE_PREFIX}-")


def session_sources(rows: Iterable[dict]) -> dict[str, str]:
    """Sitzungs-ID zu Kurz-ID des Quellen-Beads."""
    return {
        row["external_ref"]: short_id(row["id"])
        for row in rows
        if row.get("issue_type") == SOURCE_TYPE
        and row.get("external_ref")
    }


def _replacement(
    match: str, rule: Rule, sources: dict[str, str]
) -> str:
    """Der genaue Ersatz, soweit die Sitzung einen Quellen-Bead hat."""
    session = _SESSION_ID.search(match)
    if session and session[0] in sources:
        return f"Quellen-Bead {sources[session[0]]}"
    return rule.use


def scan_text(
    text: str,
    place: str,
    rules: Iterable[Rule],
    sources: dict[str, str],
) -> Iterator[Finding]:
    """Veraltete Formen je Zeile; Codeblöcke zeigen Befehle und sind
    keine Verweise."""
    in_code_block = False
    for number, line in enumerate(text.split("\n"), start=1):
        if line.lstrip().startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        for rule in rules:
            for match in rule.pattern.finditer(line):
                yield Finding(
                    f"{place}:{number}",
                    rule.name,
                    match[0],
                    _replacement(match[0], rule, sources),
                )


def _flatten(value: object) -> Iterator[str]:
    """Alle Texte eines Metadatenwerts, auch Schlüssel."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _flatten(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _flatten(item)


def bead_texts(row: dict) -> Iterator[tuple[str, str]]:
    """Feldname und Text aller geprüften Felder eines Beads."""
    for name in TEXT_FIELDS:
        if row.get(name):
            yield name, row[name]
    for text in _flatten(row.get("metadata") or {}):
        yield "metadata", text


def scan_beads(
    rows: Iterable[dict], rules: tuple[Rule, ...]
) -> Iterator[Finding]:
    """Prüft offene Beads. Geschlossene gelten als Historie; Quellen-
    Beads tragen ihre Sitzungs-ID mit Absicht."""
    rows = list(rows)
    sources = session_sources(rows)
    for row in rows:
        if (
            row.get("status") == "closed"
            or row.get("issue_type") == SOURCE_TYPE
        ):
            continue
        place = f"Bead {short_id(row['id'])}"
        for name, text in bead_texts(row):
            yield from scan_text(
                text, f"{place} {name}", rules, sources
            )


def tracked_files(root: Path, config: Config) -> list[Path]:
    """Versionierte Dateien im Prüfbereich, ohne ausgenommene Pfade."""
    listed = local["git"](
        "-C", str(root), "ls-files", "-z", "--", *config.paths
    )
    return [
        root / name
        for name in listed.split("\0")
        if name
        and not name.startswith(config.exclude)
    ]


def read_text(path: Path) -> str:
    """Dateiinhalt; Binäres und Gelöschtes gelten als leer."""
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return ""


def cited_ids(text: str) -> set[str]:
    """Kurz-IDs aller Bead-Verweise in Quellenform."""
    found: set[str] = set()
    for match in _CITED_TEXT.finditer(text):
        found.add(short_id(match[1]))
        found.update(
            short_id(item) for item in _LIST_ITEM.findall(match[2])
        )
    found.update(short_id(item) for item in _CITED_META.findall(text))
    return found


def _looks_like_id(token: str) -> bool:
    """Trennt Kurz-IDs von Wörtern („Quellen-Bead mit Typ“), Zahlen
    (Datum in einer Aufzählung) und Prüfsummen: kurz, mit Ziffer und
    Buchstabe."""
    base = token.split(".")[0]
    return (
        len(base) <= 6
        and any(char.isdigit() for char in base)
        and any(char.isalpha() for char in base)
    )


def _transcript_digests(
    directory: Path, session: str
) -> list[str] | None:
    """Prüfsummen der Transkripte einer Sitzung; ``None`` ohne Datei."""
    paths = [
        *directory.glob(f"*_{session}.jsonl"),
        *directory.glob(f"*_{session}-*.jsonl"),
    ]
    if not paths:
        return None
    digests = []
    for path in paths:
        with path.open(encoding="utf-8") as handle:
            head = json.loads(handle.readline())
        digests.append(head.get("source_digest"))
    return digests


def _classify(row: dict, config: Config, into: Inventory) -> None:
    """Ordnet eine zitierte Quelle einem Zustand zu."""
    short = short_id(row["id"])
    session = row.get("external_ref")
    if not config.transcripts.is_dir() or not config.documents.is_dir():
        into.unverifiable.append(short)
    elif not session:
        documents = config.documents.glob(f"{row['id']}_*")
        target = into.present if any(documents) else into.missing
        target.append(short)
    else:
        digests = _transcript_digests(config.transcripts, session)
        key = (row.get("metadata") or {}).get("handoff", {})
        key = key.get("source_key", "")
        parts = key.split(":")
        if digests is None:
            into.missing.append(short)
        elif len(parts) == 4 and parts[2] not in digests:
            into.changed.append(short)
        else:
            into.present.append(short)


def inventory(
    rows: list[dict], texts: Iterable[str], config: Config
) -> Inventory:
    """Berechnet aus allen Texten, welche Quellen zitiert sind und ob
    sie lokal vorliegen."""
    by_short = {short_id(row["id"]): row for row in rows}
    cited: set[str] = set()
    for text in texts:
        cited |= cited_ids(text)
    result = Inventory()
    for token in sorted(cited):
        row = by_short.get(token)
        if row is not None and row.get("issue_type") == SOURCE_TYPE:
            _classify(row, config, result)
    for text in texts:
        for match in _CITED_TEXT.finditer(text):
            tokens = [match[1], *_LIST_ITEM.findall(match[2])]
            for token in map(short_id, tokens):
                row = by_short.get(token)
                wrong_type = (
                    row is not None
                    and row.get("issue_type") != SOURCE_TYPE
                )
                unknown = row is None and _looks_like_id(token)
                if (wrong_type or unknown) and (
                    token not in result.invalid
                ):
                    result.invalid.append(token)
    return result


def load_beads(root: Path) -> list[dict] | None:
    """Alle Beads; ``None``, wenn ``bd`` hier nicht lesbar ist."""
    try:
        output = local["bd"].with_cwd(root)(
            "list",
            "--all",
            "--json",
            "--limit",
            "0",
            timeout=BD_TIMEOUT_S,
        )
        rows = json.loads(output)
    except (
        CommandNotFound,
        ProcessExecutionError,
        ProcessTimedOut,
        json.JSONDecodeError,
    ):
        return None
    return rows if isinstance(rows, list) else None


def _all_texts(
    rows: list[dict], files: list[tuple[str, str]]
) -> list[str]:
    texts = [text for _, text in files]
    for row in rows:
        if row.get("issue_type") != SOURCE_TYPE:
            texts.extend(text for _, text in bead_texts(row))
    return texts


def _summary(result: Inventory) -> str:
    return (
        f"Bestand: {len(result.missing)} von {result.cited} zitierten "
        f"Quellen fehlend, {len(result.changed)} verändert, "
        f"{len(result.unverifiable)} nicht prüfbar, "
        f"{len(result.invalid)} ungültige Verweise."
    )


def _print_report(
    findings: list[Finding], result: Inventory, beads_read: bool
) -> None:
    for finding in findings:
        print(
            f"{finding.place}: {finding.rule}: „{finding.match}“ "
            f"→ {finding.use}"
        )
    if findings or result.invalid:
        print(RULE_HINT)
    for label, ids in (
        ("Fehlend", result.missing),
        ("Verändert", result.changed),
        ("Ungültig", result.invalid),
    ):
        if ids:
            print(f"{label}: {', '.join(ids)}")
    if not beads_read:
        print("Beads nicht lesbar: nur Dateien geprüft.")
    print(f"Veraltete Verweise: {len(findings)}. {_summary(result)}")


def _session_reference(rows: list[dict], session: str) -> int:
    source = session_sources(rows).get(session[:8])
    if source is None:
        print(
            f"Kein Quellen-Bead für Sitzung {session}.", file=sys.stderr
        )
        return 1
    print(f"Quellen-Bead {source}\nbd:{source}")
    return 0


def main(
    argv: list[str] | None = None, root: Path | None = None
) -> int:
    """Prüft Dateien und Beads; Exit 1 bei veralteten Verweisen."""
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n", maxsplit=1)[0]
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--sitzung", metavar="ID")
    args = parser.parse_args(argv)
    root = root or Path.cwd()
    config = load_config(root)
    loaded = load_beads(root)
    rows = loaded or []
    if args.sitzung:
        return _session_reference(rows, args.sitzung)
    sources = session_sources(rows)
    files = [
        (path.relative_to(root).as_posix(), read_text(path))
        for path in tracked_files(root, config)
    ]
    findings = [
        finding
        for place, text in files
        for finding in scan_text(text, place, config.rules, sources)
    ]
    findings.extend(scan_beads(rows, config.rules))
    # Ohne Beads lässt sich kein Verweis beurteilen; ein frischer Klon
    # darf deshalb nicht jeden Verweis als ungültig melden.
    result = (
        Inventory()
        if loaded is None
        else inventory(rows, _all_texts(rows, files), config)
    )
    if args.json:
        print(
            json.dumps(
                {
                    "findings": [asdict(item) for item in findings],
                    "inventory": asdict(result),
                    "beads_read": loaded is not None,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        _print_report(findings, result, loaded is not None)
    return 1 if findings or result.invalid else 0


if __name__ == "__main__":
    sys.exit(main())
