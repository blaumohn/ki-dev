"""Paketneutrale Darstellung von Runden und Prüfergebnissen."""

import json
import textwrap

WIDTH = 78
REASON_LINES = 3
_REVIEW_HALTS = {"decision", "escalate"}


def _human(resumption: dict) -> tuple[str, str | None]:
    """Antwortereignis und Änderungen einer Fortsetzung darstellen.

    Technische Halte erlauben auch eine Freitextantwort; nur die
    JSON-Antwort einer Entscheidung enthält ein Ereignis.
    """
    answer = resumption.get("answer")
    event = None
    if answer is not None:
        try:
            value = json.loads(answer)
        except json.JSONDecodeError:
            value = None
        if isinstance(value, dict):
            candidate = value.get("event")
            if isinstance(candidate, str) and candidate.strip():
                event = candidate
    parts = [event or answer] if answer else []
    if resumption.get("beads"):
        parts.append(f"Bead geändert: {resumption['beads']}")
    parts += resumption.get("changes", [])
    return "; ".join(parts), event


def _answer(decision: dict) -> str:
    """``fix (AC1): Befund`` oder ``PASS``: die Antwort des Reviews."""
    answer = decision["event"]
    if decision.get("requirement_ref"):
        answer += f" ({decision['requirement_ref']})"
    detail = decision["detail"].strip()
    return f"{answer}: {detail}" if detail else answer


def _findings(label: str, decision: dict) -> list[str]:
    """Antworten und Beobachtungen vollständig unter dem Ereignis;
    Reviews vor den Prüffragen haben keine."""
    indent = " " * len(_head(label, "Review"))
    entries = [
        *(
            f"{name}: {answer}"
            for name, answer in decision.get("answers", {}).items()
        ),
        *(
            f"Beobachtung: {observation}"
            for observation in decision.get("observations", [])
        ),
    ]
    lines = []
    for entry in entries:
        rows = textwrap.wrap(
            " ".join(entry.split()),
            WIDTH - len(indent),
            subsequent_indent="  ",
        )
        lines += [indent + row for row in rows]
    return lines


def _open_observations(
    rounds: dict[int, dict[str, list[dict]]],
) -> list[str]:
    """Nach der Integration schließt nichts den Bead: Beobachtungen des
    letzten Reviews warten auf den Menschen."""
    reviews = rounds[max(rounds)].get("review", []) if rounds else []
    if not reviews:
        return []
    count = len(reviews[-1]["decision"].get("observations", []))
    if not count:
        return []
    noun = "Beobachtung" if count == 1 else "Beobachtungen"
    text = f"{count} {noun}; vor `bd close` entscheiden"
    return [_line("Offen", "", text)]


def _changed(files: list[str]) -> str:
    if not files:
        return "keine Dateiänderung"
    return "geändert: " + ", ".join(files)


def _check(check: dict) -> str:
    outcome = "bestanden" if check["passed"] else "fehlgeschlagen"
    return f"{check['name']} {outcome}"


def _line(label: str, actor: str, text: str) -> str:
    """Eine Zeile, auf ``WIDTH`` Zeichen gekürzt (``…``)."""
    head = _head(label, actor)
    text = " ".join(text.split())
    room = WIDTH - len(head)
    if len(text) > room:
        text = text[: room - 1].rstrip() + "…"
    return head + text


def _wrapped(label: str, actor: str, text: str) -> list[str]:
    """Wie :func:`_line`, aber umbrochen; Folgezeilen beginnen unter dem
    Text, nach ``REASON_LINES`` Zeilen gekürzt (``…``)."""
    head = _head(label, actor)
    room = WIDTH - len(head)
    rows = textwrap.wrap(" ".join(text.split()), room)
    if len(rows) > REASON_LINES:
        rows = rows[:REASON_LINES]
        rows[-1] = rows[-1][: room - 1].rstrip() + "…"
    indent = " " * len(head)
    return [head + rows[0], *(indent + row for row in rows[1:])]


def _head(label: str, actor: str) -> str:
    return f"  {label:<9}{actor:<10}" if actor else f"  {label:<19}"
