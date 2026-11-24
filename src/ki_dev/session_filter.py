"""Auswahlregeln für automatische Sitzungen außerhalb der Adapter.

Automatisch ist eine Sitzung, die nicht-interaktiv gestartet wurde und
keine menschliche Eingabe enthält: ``codex exec`` sowie Claude mit
``--print``, solange kein Mensch in der Sitzung eingegeben hat.
"""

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
# Für Sitzungen ohne Herkunftsmerkmal (ältere Läufe, Codex ohne exec).
_GENERATED_PROMPT = re.compile(
    r"^(?:Bauauftrag fuer Lauf|Unabhaengiger Review fuer Lauf) "
    r"[^\n]+, Runde [0-9]+\.\nArbeitsverzeichnis:"
)


def is_automatic_session(
    agent: str, path: Path, exclude_cwd: Sequence[str]
) -> bool:
    header = read_session_header(agent, path)
    if header.subagent or header.codex_exec:
        return True
    if header.cwd is not None and any(
        fnmatchcase(header.cwd, pattern)
        for pattern in (*_DEFAULT_EXCLUDES, *exclude_cwd)
    ):
        return True
    if header.claude_sdk_input and not header.later_human_input:
        return True
    return (
        header.first_user_text is not None
        and _GENERATED_PROMPT.match(header.first_user_text) is not None
    )
