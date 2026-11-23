"""Auswahlregeln für automatische Sitzungen außerhalb der Adapter."""

from __future__ import annotations

import re
from collections.abc import Sequence
from fnmatch import fnmatchcase
from pathlib import Path

from ki_dev.adapter.executors.session_metadata import (
    read_session_header,
)

_DEFAULT_EXCLUDES = (
    "*/pytest-of-*/*",
    "*/readme-check/*",
    "*/readme-walkthrough/*",
)
_GENERATED_PROMPT = re.compile(
    r"^(?:Bauauftrag fuer Lauf|Unabhaengiger Review fuer Lauf) "
    r"[^\n]+, Runde [0-9]+\.\nArbeitsverzeichnis:"
)
_GENERATED_SDK_PROMPT = re.compile(
    r"^(?:Schritt: (?!review\n)[a-z0-9_-]+\n"
    r"|(?:Schritt: review|Empfänger: Review-Agent "
    r"\(bisherige, vom Schreibagenten getrennte Sitzung\))\n"
    r"Reviewziel: [a-z0-9_-]+\n"
    r"|Empfänger: (?:Mensch|Umsetzer \(bisherige Sitzung\)"
    r"|Umsetzer \(Vorlauf fehlgeschlagen\)"
    r"|Schreibagent \(bisherige Sitzung\))\n)"
    r"Bead: [^\n]+\n\n"
)
_EXAMPLE_WORKTREE = re.compile(
    r"/ki-dev/beispiele/ki-dev\.[A-Za-z0-9]{6}/app-work\Z"
)


def is_automatic_session(
    agent: str, path: Path, exclude_cwd: Sequence[str]
) -> bool:
    header = read_session_header(agent, path)
    if header.subagent:
        return True
    if header.cwd is not None and any(
        fnmatchcase(header.cwd, pattern)
        for pattern in (*_DEFAULT_EXCLUDES, *exclude_cwd)
    ):
        return True
    if header.first_user_text is None:
        return False
    if _GENERATED_PROMPT.match(header.first_user_text):
        return True
    return header.claude_sdk_input and (
        _GENERATED_SDK_PROMPT.match(header.first_user_text) is not None
        or (
            header.cwd is not None
            and _EXAMPLE_WORKTREE.search(header.cwd) is not None
        )
    )
