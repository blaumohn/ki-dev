"""Wörtliche Repo-Zitate mit Bestätigung aus der README-Historie."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from plumbum import local
from plumbum.commands.processes import (
    ProcessExecutionError,
    ProcessTimedOut,
)
from plumbum.machines.local import CommandNotFound

START = re.compile(
    r"^<!-- zitat: ([^,\n]+), Zeilen ([1-9]\d*)-([1-9]\d*) -->$",
    re.MULTILINE,
)
BLOCK = re.compile(
    START.pattern + r"\n```[^\n`]*\n(.*?)^```\n<!-- /zitat -->$",
    re.MULTILINE | re.DOTALL,
)


@dataclass(frozen=True)
class Quote:
    source: str
    first: int
    last: int
    body: str
    block: str
    start: int
    end: int


def sync_quotes(
    root: Path, document: str, text: str, refresh: bool = False,
) -> tuple[str, list[str]]:
    """Prüfen; nur der ausdrückliche Refresh ersetzt den Zitatinhalt."""
    try:
        quotes = parse_quotes(text)
        if not quotes:
            return text, []
        shallow = git(root, "rev-parse", "--is-shallow-repository")
        if shallow.strip() != "false":
            raise ValueError(
                "Git-Historie fehlt (flacher Klon); vollständig laden"
            )
        replacements = []
        for quote in quotes:
            source = source_path(root, quote.source)
            current = lines(source.read_text(), quote)
            if not refresh:
                check_quote(root, document, quote, current)
            replacements.append(
                quote.block.replace(
                    "\n" + quote.body + "```\n<!-- /zitat -->",
                    "\n" + current + "```\n<!-- /zitat -->",
                )
            )
        for quote, replacement in reversed(
            list(zip(quotes, replacements, strict=True))
        ):
            text = text[:quote.start] + replacement + text[quote.end:]
        return text, []
    except (ValueError, OSError) as exc:
        return text, [f"{document}: {exc}"]


def parse_quotes(text: str) -> list[Quote]:
    matches = list(BLOCK.finditer(text))
    if (
        text.count("<!-- zitat:") != len(matches)
        or text.count("<!-- /zitat -->") != len(matches)
    ):
        raise ValueError(
            "Zitat-Kennzeichnung unvollständig oder ungültig"
        )
    return [
        Quote(
            m[1], int(m[2]), int(m[3]), m[4], m[0], m.start(), m.end()
        )
        for m in matches
    ]


def source_path(root: Path, name: str) -> Path:
    path = root / name
    if Path(name).is_absolute() or not path.resolve().is_relative_to(
        root.resolve()
    ):
        raise ValueError("Zitatquelle muss innerhalb des Repos liegen")
    return path


def lines(text: str, quote: Quote) -> str:
    content = text.splitlines(keepends=True)
    if quote.last < quote.first or quote.last > len(content):
        raise ValueError(f"{quote.source}: ungültiger Zeilenbereich")
    selected = "".join(content[quote.first - 1:quote.last])
    return selected if selected.endswith("\n") else selected + "\n"


def check_quote(
    root: Path, document: str, quote: Quote, current: str,
) -> None:
    baseline = reference(root, document, quote)
    if baseline is not None:
        previous = lines(
            git(root, "show", f"{baseline}:{quote.source}"), quote
        )
        if previous != current:
            raise ValueError(
                f"{quote.source}: zitierte Zeilen seit Bestätigung "
                "geändert; render-readme.py --refresh-quotes ausführen"
            )
    if quote.body != current:
        raise ValueError(
            f"{quote.source}: Zitat weicht von der Quelle ab; "
            "render-readme.py --refresh-quotes ausführen"
        )


def reference(root: Path, document: str, quote: Quote) -> str | None:
    """Letzter Commit des Blocks; neue/geänderte Blöcke gelten heute."""
    tracked = git(root, "ls-files", "--", document).splitlines()
    if document not in tracked:
        return None
    # Ein frisch hinzugefügtes Dokument kann noch ohne HEAD vorliegen.
    heads = git(
        root, "rev-parse", "--verify", "--quiet", "HEAD",
        expected=(0, 1),
    ).strip()
    if not heads:
        return None
    exists = git(root, "ls-tree", "--name-only", "HEAD", "--", document)
    if not exists.strip():
        return None
    committed = git(root, "show", f"HEAD:{document}")
    candidates = [
        item for item in parse_quotes(committed)
        if (item.source, item.first, item.last) == (
            quote.source, quote.first, quote.last
        )
    ]
    identical = [q for q in candidates if q.block == quote.block]
    if not identical:
        return None
    if len(candidates) != 1:
        raise ValueError(
            "Zitatquelle mit gleichem Bereich mehrfach verwendet"
        )
    old = identical[0]
    first = committed[:old.start].count("\n") + 1
    last = first + old.block.count("\n")
    history = git(
        root, "log", "--format=%H", "--no-patch",
        "-L", f"{first},{last}:{document}",
    ).splitlines()
    if not history:
        raise ValueError("Git-Historie des Zitats fehlt")
    return history[0]


def git(
    root: Path, *args: str, expected: tuple[int, ...] = (0,),
) -> str:
    try:
        with local.cwd(root):
            return local["git"].run(
                args=list(args), retcode=expected, timeout=10,
            )[1]
    except CommandNotFound as exc:
        raise ValueError(
            "Git fehlt; Zitate benötigen Git-Historie"
        ) from exc
    except ProcessTimedOut as exc:
        raise ValueError(
            "Zeitgrenze beim Lesen der Git-Historie"
        ) from exc
    except ProcessExecutionError as exc:
        raise ValueError(
            "Git-Historie oder zitierte Datei am Bezugspunkt fehlt "
            f"(git {args[0]}, Exit {exc.retcode})"
        ) from exc
