"""Halt im Terminal beantworten: Ereignis, Pflichtfelder, Fragen.

Der Dialog liest nur Statusdokument und Halt-Notiz, damit er auch
Läufe älterer Runtime-Versionen versteht, und liefert die Antwort für
``resume --answer``. Er schreibt auf stderr; stdout gehört dem
Ergebnis der Fortsetzung. Was eine weggelassene Frage bedeutet, legt
das Paket fest. Meldungen nennen den Feldpfad, nie die Eingabe.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from urllib.parse import quote

from jsonschema import Draft202012Validator
from rich.console import Console
from rich.text import Text

from ki_dev.flow.binding import EVENT, validate
from ki_dev.flow.contract import Flow
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.halt_questions import ANSWERS
from ki_dev.runner.history import halt_note, status_document
from ki_dev.runner.resume import check_source_halt
from ki_dev.runner.session_handoff import (
    reject_json_constant,
    required_for,
)

FREE_TEXT = "t"
"""Eingabe, die statt eines Vorschlags eigenen Text ankündigt."""


def ask_answer(
    flow: Flow, store: RunStore,
    next_step_lines: Callable[..., list[str]],
) -> str:
    """Antwort auf den Halt des Laufs als JSON erfragen.

    Hat sich der Lauf im Dialog geändert, wird die Antwort verworfen.
    Restrisiko: Zwischen dieser Prüfung und der Schreibsperre von
    ``resume`` kann ein anderer Prozess den Lauf fortsetzen. ``resume``
    prüft die Antwort dann am neuen Halt und nimmt sie an, wenn sie
    auch dort gültig ist.
    """
    record = store.load_record()
    if not isinstance(record, dict):
        raise RunStoreError(f"Lauf {store.run_id}: Datensatz fehlt")
    status = status_document(store)
    # Den Zustand eines Laufs älterer Version kennt dieser Ablauf
    # vielleicht nicht; dann prüft resume in der Version des Laufs.
    if record["state"] in flow.states:
        check_source_halt(flow, record, next_step_lines)
    _check_answerable(status)
    _check_unchanged(store, record)
    schema = halt_note(store, record)["output_schema"]
    try:
        answer = _dialog(status, schema)
    except (EOFError, KeyboardInterrupt) as exc:
        _say("")
        raise ValueError(
            "Eingabe beendet, nichts gesendet. Antworten auch mit:\n"
            f"{status['next']}"
        ) from exc
    _check_unchanged(store, record)
    return json.dumps(answer)


def _check_answerable(status: Mapping) -> None:
    """Halt ohne Antwortweg oder mit ungültigen Fragen abweisen."""
    if "commands" not in status:
        hint = (
            f"\nFortsetzen mit:\n{status['next']}"
            if "next" in status else ""
        )
        raise ValueError(
            f"Lauf {status['run_id']} ({status['status']}) nimmt keine "
            f"Antwort{hint}"
        )
    if "questions_error" in status:
        raise ValueError(
            f"Fragen des Halts ungültig ({status['questions_error']}). "
            f"Ohne Dialog antworten mit:\n{status['next']}"
        )


def _check_unchanged(store: RunStore, record: Mapping) -> None:
    current = store.load_record()
    if (not isinstance(current, dict)
            or current["revision"] != record["revision"]):
        raise RunStoreError(
            f"Lauf {store.run_id} inzwischen verändert, nichts gesendet"
        )


def _dialog(status: Mapping, schema: Mapping) -> dict:
    _say(f"Lauf {status['run_id']} wartet in {status['state']}")
    if status["reason"]:
        _say(status["reason"])
    event = _ask_event(
        status["answers"], status.get("answer_effects", {})
    )
    answer = {EVENT: event}
    for name in _required_fields(schema, event):
        answer[name] = _ask_field(
            name, schema, f"Antwort in {status['state']}"
        )
    replies = [
        _ask_question(number, question, status.get("unanswered"))
        for number, question in enumerate(
            status.get("questions", []), start=1
        )
    ]
    given = [reply for reply in replies if reply is not None]
    return {**answer, ANSWERS: given} if given else answer


def _ask_event(
    events: Sequence[str], effects: Mapping[str, str]
) -> str:
    _say("\nEreignisse:")
    for number, event in enumerate(events, start=1):
        effect = f": {effects[event]}" if event in effects else ""
        _say(f"  {number}. {event}{effect}")
    while True:
        number = _picked(_prompt("Nummer des Ereignisses"), events)
        if number is not None:
            return events[number - 1]
        _say("Ungültig: Nummer aus der Liste erwartet")


def _required_fields(schema: Mapping, event: str) -> list[str]:
    """Pflichtfelder für ``event``, die der Dialog nicht ohnehin
    erfragt."""
    names = [*schema.get("required", []), *required_for(schema, event)]
    return [
        name for name in dict.fromkeys(names)
        if name not in (EVENT, ANSWERS)
    ]


def _ask_field(name: str, schema: Mapping, where: str) -> object:
    """Feld erfragen, bis es seinen Vertrag in ``schema`` erfüllt."""
    field = schema.get("properties", {}).get(name, {})
    contract = _field_contract(name, schema) if field != {} else {}
    is_text = _takes_text(name, contract)
    _say(f"\nPflichtfeld {name} ({'Text' if is_text else 'JSON'})")
    if field != {}:
        _say(f"  Vertrag: {json.dumps(field, ensure_ascii=False)}")
    while True:
        raw = _prompt(name)
        try:
            value = raw if is_text else _parsed(raw, f"{where}.{name}")
            validate(
                {name: value}, contract, where, property_paths=True
            )
        except ValueError as exc:
            _say(f"Ungültig: {exc}")
        else:
            return value


def _field_contract(name: str, schema: Mapping) -> dict:
    """Schema, das nur das Feld ``name`` prüft. Das ganze ``schema``
    liegt darin als eigenes Dokument, damit Verweise des Feldes wie
    ``#/$defs/n`` ihr Ziel finden."""
    base = schema.get("$id", "urn:ki-dev:answer").rstrip("#")
    pointer = quote(name.replace("~", "~0").replace("/", "~1"), safe="")
    return {
        "$defs": {"answer": {**schema, "$id": base}},
        "properties": {
            name: {"$ref": f"{base}#/properties/{pointer}"},
        },
    }


def _takes_text(name: str, contract: Mapping) -> bool:
    """Ob das Feld ``type = "string"`` oder keinen ``type`` hat, auch
    über Verweise: ``object()`` hat keinen JSON-Typ, daher meldet die
    Prüfung jeden für das Feld verlangten ``type``."""
    probe = {name: object()}
    errors = Draft202012Validator(contract).iter_errors(probe)
    return all(
        error.validator_value == "string" for error in errors
        if error.validator == "type"
    )


def _parsed(raw: str, where: str) -> object:
    try:
        return json.loads(raw, parse_constant=reject_json_constant)
    except ValueError as exc:
        raise ValueError(f"{where}: ungültiges JSON") from exc


def _ask_question(
    number: int, question: Mapping, unanswered: str | None
) -> dict | None:
    """Antwort auf eine Frage; ``None``, wenn sie weggelassen wird."""
    suggestions = question["suggestions"]
    _show_question(number, question, unanswered)
    options = [
        *(["Nummer eines Vorschlags"] if suggestions else []),
        *([f"{FREE_TEXT} für eigenen Text"]
          if question["free_text"] else []),
        "leer = weglassen",
    ]
    while True:
        raw = _prompt(f"Antwort ({', '.join(options)})")
        if not raw.strip():
            return None
        suggestion = _picked(raw, suggestions)
        if suggestion is not None:
            return {"number": number, "suggestion": suggestion}
        if raw.strip() == FREE_TEXT and question["free_text"]:
            text = _prompt("Eigener Text")
            if text.strip():
                return {"number": number, "text": text}
        _say("Ungültige Eingabe")


def _show_question(
    number: int, question: Mapping, unanswered: str | None
) -> None:
    _say(f"\nFrage {number} ({question['kind']}): {question['text']}")
    _show_refs(question["refs"], "  ")
    for index, suggestion in enumerate(
        question["suggestions"], start=1
    ):
        _say(f"  {index}. {suggestion['text']}")
        _show_refs(suggestion["refs"], "     ")
    if unanswered is not None:
        _say(f"  Ohne Antwort: {unanswered}")


def _show_refs(refs: Sequence[Mapping], indent: str) -> None:
    for ref in refs:
        place = ""
        if "path" in ref:
            line = f":{int(ref['line'])}" if "line" in ref else ""
            place = f" ({ref['path']}{line})"
        _say(f"{indent}[{ref['origin']}] {ref['value']}{place}")


def _picked(raw: str, items: Sequence) -> int | None:
    """Ab 1 gezählte Nummer eines Eintrags, sonst ``None``."""
    numbers = {str(n): n for n in range(1, len(items) + 1)}
    return numbers.get(raw.strip())


def _prompt(label: str) -> str:
    """Eine Zeile lesen; ``input`` schriebe seinen Text auf stdout."""
    _say(f"{label}: ", end="")
    return input()


def _say(text: str, *, end: str = "\n") -> None:
    # Text statt str: Paketdaten sind kein Rich-Markup.
    Console(stderr=True).print(Text(text), end=end, soft_wrap=True)
