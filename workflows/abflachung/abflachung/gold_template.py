"""Markiervorlage schreiben und Gold einlesen (rein, ohne Dateizugriff).

Die Vorlage enthält je Menschnachricht in Positionsfolge die Kopfzeile
``§§ nachricht KENNUNG``, die Zeile ``geprüft: nein`` und den Text
unverändert, danach genau einen Zeilenumbruch. Der Mensch umschließt
fremde Stellen und Selbstzitate mit den Zeichenpaaren aus der
Markierung und setzt ``geprüft: ja``. Gold sind je Nachricht die
Bereiche (Codepunkte im Text des Bestands) beider Arten; der Rest ist
eigen. Leerraum (``str.isspace``) zählt beim Abgleich nicht.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from .contract import ContractError
from .gold_contract import MARKERS

HEAD = "§§ "
CHECKED = "geprüft: ja"
UNCHECKED = "geprüft: nein"
FOREIGN = "fremd"
SELF = "selbstzitat"
_HEADER = re.compile(r"§§ nachricht (\S+)")


def template_text(messages: Sequence[Mapping], marking: Mapping) -> str:
    """Vorlage aller Menschnachrichten; ein Markierzeichen oder eine
    Zeile mit Anfang ``§§ `` im Text ist ein Fehler mit Kennung."""
    users = _user_messages(messages)
    for message in users:
        _check_unmarked(message, marking)
    return "".join(
        f"{HEAD}nachricht {m['kennung']}\n{UNCHECKED}\n{m['text']}\n"
        for m in users
    )


def read_gold(
    content: str,
    file: str,
    messages: Sequence[Mapping],
    marking: Mapping,
) -> list[dict]:
    """Gold je Menschnachricht in Positionsfolge aus der markierten
    Vorlage."""
    users = {m["kennung"]: m for m in _user_messages(messages)}
    blocks = _blocks(content.split("\n"), file, users)
    return [
        _gold(
            kennung,
            users[kennung]["text"],
            blocks[kennung],
            file,
            marking,
        )
        for kennung in users
    ]


def _user_messages(messages: Sequence[Mapping]) -> list[Mapping]:
    return sorted(
        (m for m in messages if m["rolle"] == "user"),
        key=lambda m: m["position"],
    )


def _check_unmarked(message: Mapping, marking: Mapping) -> None:
    """Nur die vier Markierzeichen zählen, nicht Pfade der
    Markierung (abflachung, vorlage)."""
    text = message["text"]
    if any(marking[name] in text for name in MARKERS) or any(
        line.startswith(HEAD) for line in text.split("\n")
    ):
        raise ContractError(
            f"{message['kennung']}: Markierzeichen oder Kopfzeile "
            "im Text"
        )


def _blocks(
    lines: list[str], file: str, users: Mapping
) -> dict[str, list[tuple[int, str]]]:
    """Zeilen je Kennung (mit Zeilennummer) nach der geprüft-Zeile."""
    blocks: dict[str, list[tuple[int, str]]] = {}
    current = None
    status = 0
    for number, line in enumerate(lines, start=1):
        if line.startswith(HEAD):
            current = _header(line, number, file, users, blocks)
            blocks[current] = []
            _check_status(lines, number, file, current)
            status = number + 1
        elif current is None:
            if line and not line.isspace():
                raise ContractError(
                    f"{file}: Zeile {number}: "
                    "Text vor der ersten Kopfzeile"
                )
        elif number != status:
            blocks[current].append((number, line))
    missing = [kennung for kennung in users if kennung not in blocks]
    if missing:
        raise ContractError(
            f"{file}: Zeile {len(lines)}: Nachricht {missing[0]} fehlt"
        )
    return blocks


def _header(line, number, file, users, blocks) -> str:
    match = _HEADER.fullmatch(line.rstrip())
    where = f"{file}: Zeile {number}"
    if match is None:
        raise ContractError(f"{where}: Kopfzeile ungültig")
    kennung = match.group(1)
    if kennung not in users:
        raise ContractError(f"{where}: Kennung außerhalb des Bestands")
    if kennung in blocks:
        raise ContractError(f"{where}: Kennung doppelt")
    return kennung


def _check_status(lines, number, file, kennung) -> None:
    status = lines[number].rstrip() if number < len(lines) else ""
    where = f"{file}: Zeile {number + 1}: {kennung}"
    if status == UNCHECKED:
        raise ContractError(f"{where}: nicht geprüft")
    if status != CHECKED:
        raise ContractError(f"{where}: Zeile „{CHECKED}“ fehlt")


def _gold(kennung, text, block, file, marking) -> dict:
    """Bereiche der Nachricht; die Zeichen ohne Markierung und ohne
    Leerraum müssen denen des Bestands gleichen."""
    marked = _strip_marks(block, file, marking)
    original = [i for i, char in enumerate(text) if not char.isspace()]
    for index, (char, number, _) in enumerate(marked):
        if index >= len(original) or text[original[index]] != char:
            _differs(file, number, kennung)
    if len(marked) != len(original):
        _differs(file, block[-1][0] if block else 0, kennung)
    labels = [label for _, _, label in marked]
    return {
        "kennung": kennung,
        FOREIGN: _ranges(labels, original, FOREIGN),
        SELF: _ranges(labels, original, SELF),
    }


def _differs(file: str, number: int, kennung: str):
    raise ContractError(
        f"{file}: Zeile {number}: {kennung}: Text weicht vom Bestand ab"
    )


def _strip_marks(
    block, file, marking
) -> list[tuple[str, int, str | None]]:
    """Zeichen ohne Leerraum mit Zeile und Art; offene,
    verschachtelte und gekreuzte Zeichen sind Fehler."""
    pairs = {
        marking["fremd_anfang"]: (FOREIGN, marking["fremd_ende"]),
        marking["selbst_anfang"]: (SELF, marking["selbst_ende"]),
    }
    closers = {end for _, end in pairs.values()}
    marks = sorted([*pairs, *closers], key=len, reverse=True)
    chars: list[tuple[str, int, str | None]] = []
    open_: tuple[str, str, int] | None = None
    for number, line in block:
        where = f"{file}: Zeile {number}"
        index = 0
        while index < len(line):
            mark = next(
                (m for m in marks if line.startswith(m, index)), None
            )
            if mark is None:
                if not line[index].isspace():
                    chars.append(
                        (line[index], number, open_ and open_[0])
                    )
                index += 1
                continue
            if mark in pairs:
                if open_ is not None:
                    raise ContractError(
                        f"{where}: Markierung verschachtelt"
                    )
                open_ = (*pairs[mark], number)
            elif open_ is None or open_[1] != mark:
                raise ContractError(f"{where}: Endzeichen ohne Anfang")
            else:
                open_ = None
            index += len(mark)
    if open_ is not None:
        raise ContractError(
            f"{file}: Zeile {open_[2]}: Markierung offen"
        )
    return chars


def _ranges(labels, original, label) -> list[list[int]]:
    """Zusammenhängende Läufe einer Art als Codepunktbereiche im Text
    des Bestands."""
    ranges: list[list[int]] = []
    for index, current in enumerate(labels):
        if current != label:
            continue
        if index > 0 and labels[index - 1] == label:
            ranges[-1][1] = original[index] + 1
        else:
            ranges.append([original[index], original[index] + 1])
    return ranges
