"""Charakterisierungsnetz für die Projektion: exakte Ausgaben.

Jede Variante vergleicht Übergabetext, Fortschrittsmeldungen und
Exitcode mit einer Datei unter ``tests/golden/handoff/``. Zeitstempel,
temporäre Pfade und der Python-Pfad werden vor dem Vergleich ersetzt.
Eine gewollte Änderung
wird mit ``UPDATE_GOLDEN=1`` neu geschrieben und im Diff begründet;
ohne den Schalter ist jede Abweichung ein Fehler.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

from ki_dev.handoff.options import PreflightRequest
from ki_dev.ops.checks import preflight_output
from tests.checks_empty_fixtures import commit_project
from tests.fake_bd_command import BdScript
from tests.guideline_fixtures import PHASES, write_guidelines
from tests.handoff_fixtures import (
    FULL,
    _command,
    _preflight_project,
    write_smoke_preflight,
)
from tests.turn_helpers import project_turn

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)

GOLDEN = Path(__file__).parent / "golden" / "handoff"

FAIL = "import sys; sys.exit(1)"
PREFLIGHT = {
    "event": "checks_passed",
    "facts": ["full_checks"],
    "report": None,
    "finding": None,
}


QUESTIONS = ("invalid_input", "fake_only", "out_of_scope")
"""Prüffragen von flow/implement.toml."""


def _verdict(
    event: str, ref: str | None = None, *, answers: bool = False
) -> str:
    """Review-Antwort; ``answers`` ergänzt Antworten auf die
    Prüffragen und Beobachtungen (implement)."""
    detail = {"PASS": "", "fix": "Test fehlt"}.get(event, "Umfang?")
    value: dict[str, object] = {
        "event": event, "detail": detail, "requirement_ref": ref,
    }
    if answers:
        value["answers"] = dict.fromkeys(QUESTIONS, "nichts gefunden")
        value["observations"] = []
    return json.dumps(value)


RESULT = json.dumps({"feedback": "Befund: A ist belegt (a.txt:1)."})
INVESTIGATE_CASES = [
    ("investigate-write", None, "investigate", "investigate", {}),
    (
        "investigate-review",
        None,
        "investigate",
        "investigate.review",
        {"investigate": RESULT},
    ),
    (
        "investigate-review-fix",
        None,
        "investigate",
        "investigate.review",
        {"investigate": RESULT,
         "investigate.review": _verdict("fix", "AC1")},
    ),
    (
        "investigate-corrected",
        None,
        "investigate",
        "investigate.correction",
        {"investigate": RESULT,
         "investigate.correction": json.dumps(
             {"feedback": "Befund korrigiert: A ist belegt (b.txt:2)."}
         )},
    ),
    (
        "investigate-decision-correct",
        None,
        "investigate",
        "investigate.decision",
        {"investigate": RESULT,
         "investigate.decision": CORRECT,
         "investigate.review": _verdict("decision")},
    ),
]
"""Untersuchung: Erst- und Folgeübergaben (flow/investigate.toml)."""

# (Name, Vorlauf-Prüfung oder None, Ablauf, Zustand, Antworten)
CASES = [
    *(
        (f"{phase}-write", None, phase, phase, {})
        for phase in ("map", "graph", "materialize")
    ),
    ("implement-write", None, "implement", "implement", {}),
    # Phase cut von materialize: Schnitt und getrennte Schnittprüfung.
    ("cut-write", None, "materialize", "cut", {}),
    ("cut-review", None, "materialize", "cut.review", {}),
    *(
        (f"{phase}-review", None, phase, f"{phase}.review", {})
        for phase in ("map", "graph", "materialize")
    ),
    (
        "implement-empty",
        "print(1)",
        "implement",
        "implement",
        {"implement": "{}"},
    ),
    (
        "implement-written",
        "print(1)",
        "implement",
        "implement",
        {"implement": '{"feedback": "Test bestanden"}'},
    ),
    (
        "implement-corrected",
        "print(1)",
        "implement",
        "implement.correction",
        {"implement.correction": '{"feedback": "Test ergänzt"}'},
    ),
    (
        "implement-corrected-red",
        FAIL,
        "implement",
        "implement.correction",
        {"implement.correction": "{}"},
    ),
    (
        "implement-corrected-partial",
        "print(1)",
        "implement",
        "implement.correction",
        {"implement.correction": "{}"},
    ),
    (
        "map-corrected",
        None,
        "map",
        "map.correction",
        {"map.correction": "{}"},
    ),
    (
        "map-review-fix",
        None,
        "map",
        "map.review",
        {"map.review": _verdict("fix", "AC1")},
    ),
    (
        "map-review-pass",
        None,
        "map",
        "map.review",
        {"map.review": _verdict("PASS")},
    ),
    (
        "implement-decision-correct",
        None,
        "implement",
        "implement.decision",
        {"implement.decision": CORRECT,
         "implement.review": _verdict("decision", answers=True)},
    ),
    *(
        (
            f"implement-review-{name}",
            None,
            "implement",
            "implement.review",
            {
                "implement.review": verdict,
                "implement.preflight": json.dumps(PREFLIGHT),
            },
        )
        for name, verdict in (
            ("pass", _verdict("PASS", answers=True)),
            ("fix-bound", _verdict("fix", "AC1", answers=True)),
            ("fix-unbound", _verdict("fix", "AC9", answers=True)),
            ("source", _verdict("source", answers=True)),
            ("decision", _verdict("decision", answers=True)),
        )
    ),
    *INVESTIGATE_CASES,
]


@pytest.fixture
def bd(monkeypatch, tmp_path_factory):
    fake = BdScript(
        tmp_path_factory.mktemp("bd"),
        stdout=json.dumps([FULL]),
        stderr="",
    )
    fake.install(monkeypatch)
    return fake


@pytest.mark.parametrize(
    ("name", "check", "flow", "state", "answers"),
    CASES,
    ids=[c[0] for c in CASES],
)
def test_projection_output_matches_golden(
    name, check, flow, state, answers, bd, tmp_path, monkeypatch, capsys
):
    if check is not None:
        # Die argv-Kürzung hinge sonst vom Pfad des venv ab;
        # geprüft ist sie in test_handoff_preflight.py.
        monkeypatch.setattr(
            preflight_output, "_MAX_ARGV_DISPLAY_CHARS", 10_000
        )
        _preflight_project(
            tmp_path, checks=f"[{_command('tests', check)}]"
        )
    elif name in ("implement-write", "cut-write", "cut-review"):
        write_smoke_preflight(tmp_path)
    write_guidelines(tmp_path, (*PHASES, "investigate"))
    if name == "implement-empty":
        commit_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    preflight = PreflightRequest(
        {}, {"tests": "nur Doku"}
        if name == "implement-corrected-partial" else {},
        parallel=1,
    )
    result = project_turn(
        flow, state, tuple(answers.items()), preflight=preflight
    )
    _compare(name, result, capsys.readouterr().err, tmp_path)


def _compare(name: str, result, stderr: str, tmp_path: Path) -> None:
    actual = _normalized(
        f"exit: {result.exit_code}\n"
        f"--- stdout ---\n{result.text}"
        f"--- stderr ---\n{stderr}",
        tmp_path,
    )
    path = GOLDEN / f"{name}.txt"
    if os.environ.get("UPDATE_GOLDEN") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8")
    assert path.exists(), f"{path.name} fehlt: UPDATE_GOLDEN=1 setzen"
    assert actual == path.read_text(encoding="utf-8")


def _normalized(text: str, tmp_path: Path) -> str:
    text = text.replace(str(tmp_path.resolve()), "<TMP>")
    text = text.replace(str(tmp_path), "<TMP>")
    text = text.replace(sys.executable, "<PY>")
    text = re.sub(r"vorlauf-start=\S+", "vorlauf-start=<ZEIT>", text)
    return re.sub(r"\d{8}T\d{6}\.\d+Z", "<STEMPEL>", text)


CORRECTION_SENTENCE = (
    "Auch nach Korrekturen gehört der vollständige, aktuelle Befund "
    "samt Vorschlägen in deine Antwort."
)
AGAIN_SENTENCE = (
    "Prüfe bei erneutem Review den vollständigen korrigierten Befund "
    "auch auf neue Abweichungen."
)
ANSWER_DONE_INVITATION = "genau ein JSON-Objekt: {} oder"


def _golden_text(name: str) -> str:
    return (GOLDEN / f"{name}.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("name", "present", "absent"),
    [
        ("investigate-write", None, CORRECTION_SENTENCE),
        ("investigate-review", None, AGAIN_SENTENCE),
        ("investigate-review-fix", CORRECTION_SENTENCE, None),
        ("investigate-decision-correct", CORRECTION_SENTENCE, None),
        ("investigate-corrected", AGAIN_SENTENCE, None),
    ],
)
def test_investigate_round_sentences_only_in_follow_ups(
    name, present, absent
):
    text = _golden_text(name)
    if present is not None:
        assert present in text
    if absent is not None:
        assert absent not in text


@pytest.mark.parametrize(
    "name", ["investigate-review-fix", "investigate-decision-correct"]
)
def test_investigate_correction_asks_for_the_full_finding(name):
    text = _golden_text(name)
    assert '{"feedback": "vollständiger Befund und Vorschläge"}' in text
    assert ANSWER_DONE_INVITATION not in text
