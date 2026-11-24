"""Gemeinsame Bausteine beider Codex-Rolloutformate.

Neutral fuer ``codex_transcript`` (heutiges Format, Einstieg) und
``codex_transcript_legacy`` (aelteres Format ohne ``ordinal``); keines
der beiden wird von hier importiert. Diagnosen nennen nur Pruefcode,
Zeile, Feldpfad und Zaehler -- nie Gespraechsinhalte.
"""

from __future__ import annotations

from dataclasses import dataclass

from .session_transcript import (
    EmptyTranscriptError,
    TranscriptError,
    TranscriptMessage,
    is_timestamp,
)

MAX_CASES = 10
# Einziger Befund ohne jede Nachricht: leere Sitzung, kein Formatfehler.
EMPTY_CODE = "T0"
_PHASES = {"final_answer"}
_KNOWN_PHASES = {"final_answer", "commentary"}
FORMAT_NOTE = (
    "Hinweis: Plausibilitaets-/Formatabweichung gegenueber dem "
    "unterstuetzten Dialogformat; kein bewiesener CLI-Versionswechsel"
)


@dataclass(frozen=True)
class Hit:
    line: int
    role: str
    text: str
    turn: object
    ordinal: object
    timestamp: str | None


class Findings:
    """Faelle je Pruefcode, je Pruefung hoechstens ``MAX_CASES``."""

    def __init__(self) -> None:
        self._by_code: dict[str, tuple[str, list[str], int]] = {}

    def add(self, code: str, title: str, case: str) -> None:
        _, cases, total = self._by_code.get(code, (title, [], 0))
        if len(cases) < MAX_CASES:
            cases.append(case)
        self._by_code[code] = (title, cases, total + 1)

    def problems(self) -> tuple[str, ...]:
        out = []
        for code, (title, cases, total) in sorted(
            self._by_code.items()
        ):
            omitted = total - len(cases)
            more = f"; {omitted} weitere ausgelassen" if omitted else ""
            out.append(
                f"{code} {title} ({total}x): " + "; ".join(cases) + more
            )
        return tuple(out)

    def has(self, code: str) -> bool:
        return code in self._by_code

    def raise_if_any(self, *, own_meta: bool) -> None:
        """Leer ist die Sitzung nur mit belegtem eigenem session_meta;
        ohne es bleibt T0 ein Fehler (fremde oder umgebaute Datei)."""
        if not self._by_code:
            return
        problems = self.problems() + (FORMAT_NOTE,)
        if own_meta and set(self._by_code) == {EMPTY_CODE}:
            raise EmptyTranscriptError(problems)
        raise TranscriptError(problems)


def assistant_hit(
    entry: dict, payload: dict, line: int, findings: Findings
) -> Hit | None:
    """Assistentennachricht mit ``phase``: nur ``final_answer``."""
    phase = payload.get("phase")
    if not isinstance(phase, str) or phase not in _KNOWN_PHASES:
        suspect(findings, line, "payload.phase")
        return None
    if phase not in _PHASES:
        return None
    return assistant_text_hit(entry, payload, line, findings)


def assistant_text_hit(
    entry: dict, payload: dict, line: int, findings: Findings
) -> Hit | None:
    text = join_texts(payload.get("content"), "output_text")
    if text is None:
        suspect(findings, line, "payload.content")
        return None
    turn = get(
        payload, "internal_chat_message_metadata_passthrough", "turn_id"
    )
    return Hit(
        line,
        "assistant",
        text,
        turn,
        entry.get("ordinal"),
        message_timestamp(entry, line, findings),
    )


def get(value: object, *path: str) -> object:
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def join_texts(content: object, wanted_type: str) -> str | None:
    if not isinstance(content, list):
        return None
    parts = [
        part["text"]
        for part in content
        if isinstance(part, dict)
        and part.get("type") == wanted_type
        and isinstance(part.get("text"), str)
    ]
    return "\n".join(parts) if parts else None


def suspect(findings: Findings, line: int, path: str) -> None:
    findings.add(
        "T5",
        "Eintrag sieht wie eine Nachricht aus, passt aber nicht",
        f"Zeile {line} {path}",
    )


def message_timestamp(
    entry: dict, line: int, findings: Findings
) -> str | None:
    """Fehlt der Zeitstempel, bleibt er fehlend; ein vorhandener
    ungueltiger Wert ist ein Fehler."""
    if "timestamp" not in entry:
        return None
    stamp = entry["timestamp"]
    if not is_timestamp(stamp):
        findings.add(
            "T8",
            "Zeitstempel fehlt oder ist ungueltig",
            f"Zeile {line} timestamp",
        )
        return None
    return stamp


def check_not_empty(hits: list[Hit], findings: Findings) -> None:
    # T1/T2 sind nur Zaehler (dialog_advisories); ohne jede Nachricht
    # ist das Transkript aber kein Erfolg.
    if not hits:
        findings.add(
            EMPTY_CODE,
            "keine Dialognachrichten gefunden",
            "user=0, assistant=0",
        )


def check_texts(hits: list[Hit], findings: Findings) -> None:
    for hit in hits:
        if not hit.text.strip():
            findings.add("T6", "leerer Text", f"Zeile {hit.line}")


def to_messages(ordered: list[Hit]) -> tuple[TranscriptMessage, ...]:
    return tuple(
        TranscriptMessage(
            ordinal=h.ordinal,
            role=h.role,
            text=h.text,
            source_line=h.line,
            position=position,
            timestamp=h.timestamp,
        )
        for position, h in enumerate(ordered, 1)
    )
