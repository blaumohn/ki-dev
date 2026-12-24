"""Roh-Sitzungen des Hosts, die ein Turn laut Werkzeugprotokoll las.

Eingabe sind die Werkzeugaufrufe eines Turns als ``(Werkzeug,
Eingabe)``. Ausgewertet werden ``Read.file_path``, ``Grep.path``,
``Glob.path``/``Glob.pattern`` und ``Bash.command``. Gemeldet werden
nur Pfade unter ``.claude/projects`` und ``.codex/sessions`` des Homes,
nie Inhalte oder Befehlstexte, etwa ``claude:projects/x/a.jsonl``. Ein
Ordnerziel bleibt ein Ordnerpfad. Ein Pfad endet vor dem ersten
Bestandteil mit Platzhalter, Ersetzung oder einem Zeichen außerhalb
von ``[A-Za-z0-9._-]``.

Durchsucht ``Grep.path`` oder ein Befehl mit ``rg`` oder ``find``
einen Vorfahren einer Wurzel (etwa ``~/.claude``, ``~`` oder
``/home/agent``), wird jede enthaltene Wurzel ganz gemeldet
(``claude:projects``, ``codex:sessions``).

Als Home gelten ``~``, ``$HOME``, ``${HOME}``, das Home im Container
und das übergebene Host-Home. Restgrenzen: Der Befehlstext wird nur
nach Mustern durchsucht. Ein ``cd`` mit danach relativem Pfad, Pfade in
Variablen oder Ersetzungen und Globs über den Wurzelnamen (etwa
``~/.c*/projects``) bleiben ungemeldet, ebenso ein Vorfahr in anderen
Befehlen als ``rg`` und ``find`` (etwa ``grep -r``). In einem Befehl
mit ``rg`` oder ``find`` gilt jeder Vorfahr als durchsucht. Turns ohne
Budget (Textausgabe) haben kein Werkzeugprotokoll und bekommen keine
Meldung.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable, Iterator, Mapping
from itertools import takewhile

from ki_dev.agent_blind_home import CONTAINER_HOME
from ki_dev.agent_session_mounts import SESSION_ROOTS

# Gemeldete Pfadbestandteile; Projektordner der Claude-CLI und
# Sitzungsdateien kommen damit aus.
_PART = re.compile(r"[A-Za-z0-9._-]+")
# Zeichen, die im Befehlstext einen Pfad beenden.
_PATH_END = "\\s'\"`;|&<>(),=:#"
# Befehle, die einen Ordnerbaum durchsuchen.
_TREE_COMMAND = re.compile(r"(?<![\w./-])(?:rg|find)(?![\w.-])")


def raw_session_reads(
    tool_uses: Iterable[tuple[str, Mapping[str, object]]],
    own_session: str | None,
    home: str,
) -> tuple[str, ...]:
    """Sortierte Roh-Sitzungspfade ohne Dubletten. ``own_session`` ist
    die Claude-Sitzung des Aufrufs; ihre Datei wird nicht gemeldet.
    ``home`` ist das Host-Home, ein absoluter Pfad."""
    if not posixpath.isabs(home):
        raise ValueError("home ist kein absoluter Pfad")
    roots = _roots(home)
    found = {
        label
        for tool, given in tool_uses
        for target, tree in _targets(tool, given, roots)
        for label in _labels(target, tree, roots)
        if not _is_own(label, own_session)
    }
    return tuple(sorted(found))


def _roots(home: str) -> tuple[str, ...]:
    """Schreibweisen des Homes, längste zuerst (für die Suche im
    Befehlstext)."""
    roots = {
        "~", "$HOME", "${HOME}", CONTAINER_HOME,
        posixpath.normpath(home),
    }
    return tuple(sorted(roots, key=len, reverse=True))


def _targets(
    tool: str, given: Mapping[str, object], roots: tuple[str, ...]
) -> Iterator[tuple[str, bool]]:
    """Pfadangaben eines Werkzeugaufrufs und ob das Werkzeug dort einen
    Ordnerbaum durchsucht; andere Werkzeuge und Nicht-Texte nennen
    keinen Pfad."""
    for field in {
        "Read": ("file_path",), "Grep": ("path",), "Glob": ("path",),
    }.get(tool, ()):
        if isinstance(given.get(field), str):
            yield given[field], tool == "Grep"
    if tool == "Glob" and isinstance(given.get("pattern"), str):
        yield _glob_target(given, given["pattern"], roots), False
    if tool == "Bash" and isinstance(given.get("command"), str):
        command = given["command"]
        tree = _TREE_COMMAND.search(command) is not None
        for path in _command_paths(command, roots):
            yield path, tree


def _glob_target(
    given: Mapping[str, object], pattern: str, roots: tuple[str, ...]
) -> str:
    """Ein Muster ohne eigene Wurzel gilt relativ zu ``path``."""
    path = given.get("path")
    if _root_of(pattern, roots) is None and isinstance(path, str):
        return posixpath.join(path, pattern)
    return pattern


def _command_paths(command: str, roots: tuple[str, ...]) -> list[str]:
    """Pfade im Befehlstext, die mit einer Schreibweise des Homes
    beginnen, auch das Home allein."""
    alternatives = "|".join(map(re.escape, roots))
    pattern = (
        rf"(?<![\w./~$-])(?:{alternatives})"
        rf"(?:/[^{_PATH_END}]*)?(?![^{_PATH_END}])"
    )
    return re.findall(pattern, command)


def _labels(
    target: str, tree: bool, roots: tuple[str, ...]
) -> tuple[str, ...]:
    """``claude:projects/…`` oder ``codex:sessions/…`` für einen Pfad
    unter einer Roh-Sitzungswurzel; bei ``tree`` für einen Vorfahren
    jede enthaltene Wurzel."""
    path = posixpath.normpath(target)
    root = _root_of(path, roots)
    if root is None:
        above = tree and any(_is_ancestor(path, home) for home in roots)
        return _contained("") if above else ()
    rest, complete = _literal(path[len(root):])
    for base in SESSION_ROOTS:
        if rest == base or rest.startswith(base + "/"):
            return (_label(rest),)
    return _contained(rest) if tree and complete else ()


def _literal(below_root: str) -> tuple[str, bool]:
    """Normalisierter Pfad unter dem Home bis vor den ersten nicht
    meldbaren Bestandteil und ob der ganze Pfad meldbar war."""
    parts = below_root.strip("/").split("/") if below_root else []
    literal = list(takewhile(_PART.fullmatch, parts))
    rest = posixpath.normpath("/" + "/".join(literal)).lstrip("/")
    return rest, len(literal) == len(parts)


def _contained(rest: str) -> tuple[str, ...]:
    """Wurzeln unter dem Vorfahren ``rest`` des Homes (``""``: das
    Home selbst oder darüber)."""
    return tuple(
        _label(base) for base in SESSION_ROOTS
        if not rest or base.startswith(rest + "/")
    )


def _label(rest: str) -> str:
    return rest.removeprefix(".").replace("/", ":", 1)


def _is_ancestor(path: str, home: str) -> bool:
    """``path`` liegt als absoluter Pfad über ``home``."""
    return posixpath.isabs(home) and (
        path == "/" or home.startswith(path + "/")
    )


def _root_of(path: str, roots: tuple[str, ...]) -> str | None:
    return next(
        (
            root for root in roots
            if path == root or path.startswith(root + "/")
        ),
        None,
    )


def _is_own(label: str, own_session: str | None) -> bool:
    """Die Sitzungsdatei ``claude:projects/<Projekt>/<ID>.jsonl`` des
    Aufrufs und ihr gleichnamiger Ordner."""
    parts = label.split("/")
    return (
        own_session is not None
        and parts[0] == "claude:projects"
        and len(parts) >= 3
        and parts[2] in (own_session, f"{own_session}.jsonl")
    )
