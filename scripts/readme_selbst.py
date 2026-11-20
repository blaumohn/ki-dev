"""README-Tabelle der mit ki-dev erzeugten Commits seit 2026-11-12."""

import re
import shlex
from collections import Counter
from pathlib import Path

from plumbum import local
from plumbum.commands.processes import (
    ProcessExecutionError,
    ProcessTimedOut,
)
from plumbum.machines.local import CommandNotFound

START = "<!-- readme-selbst -->"
END = "<!-- /readme-selbst -->"
BLOCK = re.compile(
    rf"^{START}\n.*?^{END}$", re.MULTILINE | re.DOTALL,
)
LOG_ARGS = (
    "log", "HEAD", "--since=2026-11-12T00:00:00Z", "--format=%cs",
    "--extended-regexp", "--grep=^Generated-by: ki-dev( |$)",
)
COMMAND = shlex.join(("git", *LOG_ARGS))
HEADERS = {
    "README.md": "| Tag | Commits mit Generated-by: ki-dev |",
    "README.en.md": "| Day | Commits with Generated-by: ki-dev |",
}


def sync_self_commits(
    root: Path, document: str, text: str, check: bool,
) -> tuple[str, list[str]]:
    if document not in HEADERS:
        return text, []
    matches = list(BLOCK.finditer(text))
    if (
        text.splitlines().count(START) != 1
        or text.splitlines().count(END) != 1
        or len(matches) != 1
    ):
        return text, [
            f"{document}: Selbst-Tabelle unvollständig oder mehrfach"
        ]
    if check:
        body = matches[0][0]
        required = (
            HEADERS[document], "|---|---|", f"```bash\n{COMMAND}\n```",
        )
        if not all(part in body for part in required):
            return text, [
                f"{document}: Selbst-Tabelle braucht Tabellenkopf "
                "und Befehl"
            ]
        return text, []
    try:
        counts = commit_counts(root)
    except ValueError as exc:
        return text, [f"{document}: {exc}"]
    rows = [f"| {day} | {counts[day]} |" for day in sorted(counts)]
    if not rows:
        empty = "keine" if document == "README.md" else "none"
        rows = [f"| {empty} | 0 |"]
    body = "\n".join((
        START, HEADERS[document], "|---|---|", *rows,
        "", "```bash", COMMAND, "```", END,
    ))
    return BLOCK.sub(lambda _: body, text), []


def commit_counts(root: Path) -> Counter[str]:
    try:
        with local.cwd(root):
            output = local["git"].run(
                args=LOG_ARGS, retcode=0, timeout=10,
            )[1]
    except CommandNotFound as exc:
        raise ValueError(
            "Git fehlt; Selbst-Tabelle benötigt Git-Historie"
        ) from exc
    except ProcessTimedOut as exc:
        raise ValueError(
            "Zeitgrenze beim Zählen der ki-dev-Commits"
        ) from exc
    except ProcessExecutionError as exc:
        raise ValueError(
            "Git-Historie für Selbst-Tabelle nicht lesbar "
            f"(Exit {exc.retcode})"
        ) from exc
    return Counter(output.splitlines())
