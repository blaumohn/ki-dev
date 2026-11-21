"""Abnahmekriterien gegen Prüfeinträge abgleichen."""

from __future__ import annotations

import re
import shlex
import shutil
from collections.abc import Iterable, Sequence

from ki_dev.ops.checks.preflight_config import CommandSpec
from ki_dev.ops.context.bead_input import BeadInput, criteria_with_refs

_SPAN = re.compile(r"`([^`\n]+)`")
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*\Z")
_TEST_PATH = re.compile(r"tests/.+\.py\Z")


def criteria_without_checks(
    issue: BeadInput, checks: Iterable[CommandSpec],
) -> tuple[str, ...]:
    """Fehlende Prüfeinträge in Textreihenfolge melden."""
    entries = [spec.argv for spec in checks]
    missing = []
    for ref, text in criteria_with_refs(issue):
        seen = set()
        for span in _SPAN.findall(text):
            if span in seen:
                continue
            seen.add(span)
            words = _tokens(span)
            if words and _is_check(words) and not any(
                _matches(words, argv) for argv in entries
            ):
                missing.append(
                    f"Kriterium {ref.removeprefix('AC')}: "
                    f"`{span}` ohne [[tests]]-Eintrag"
                )
    return tuple(missing)


def _tokens(span: str) -> list[str]:
    try:
        return shlex.split(span)
    except ValueError:
        return []


def _is_check(words: list[str]) -> bool:
    if len(words) == 1:
        return bool(_TEST_PATH.fullmatch(words[0]))
    if len(words) < 2:
        return False
    index = 0
    while index < len(words) and _ASSIGNMENT.fullmatch(words[index]):
        index += 1
    if index < len(words) and words[index] == "env":
        index += 1
    return index < len(words) and (
        "/" in words[index] or shutil.which(words[index]) is not None
    )


def _matches(words: list[str], argv: Sequence[str]) -> bool:
    return any(
        list(argv[index:index + len(words)]) == words
        for index in range(len(argv) - len(words) + 1)
    )
