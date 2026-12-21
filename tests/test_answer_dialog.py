"""answer: Halt im Terminal beantworten und fortsetzen."""

import json
import os
import sys

import pytest

from ki_dev.run_store import RunStore
from tests.halt_question_package import (
    ANSWERS,
    FLOW_TEXT,
    HALT,
    QUESTIONS,
    SECRET,
    ask_package,
    ask_resume,
    ask_start,
    ask_status,
    run_files,
    saved,
)
from tests.test_flow_package_external import (  # noqa: F401
    external_package,
    invoke,
)
from tests.test_runner_cli_package import invoke as invoke_shipped
from tests.test_runner_give_up import (  # noqa: F401
    project,
    stopped,
    store,
)
from tests.test_runtime_version import FIRST, make_version

ACCEPT = "1"
COUNT = (
    'answer_schema = { required = ["count"], '
    'properties = { count = { type = "integer" } } }\n'
)
COUNT_BY_REF = (
    'answer_schema = { "$defs" = { n = { type = "integer" } }, '
    'required = ["count"], '
    'properties = { count = { "$ref" = "#/$defs/n" } } }\n'
)
NOTE = (
    'answer_schema = { properties = { note = { type = "string", '
    'minLength = 3 } }, allOf = [{ if = { properties = { '
    'event = { const = "again" } } }, '
    'then = { required = ["note"] } }] }\n'
)


class Replaced(Exception):
    """Gefälschtes os.execv: Prozess wäre ersetzt worden."""


@pytest.fixture
def typed(monkeypatch):
    """Eingaben vorgeben; danach endet die Eingabe. Eine Ausnahme als
    Eingabe wird geworfen, eine Funktion vorher aufgerufen."""
    def set_lines(*lines):
        rest = iter(lines)

        def read():
            line = next(rest, EOFError())
            if callable(line):
                line = line()
            if isinstance(line, BaseException):
                raise line
            return line

        monkeypatch.setattr("builtins.input", read)
        return rest

    return set_lines


@pytest.fixture
def execv(monkeypatch):
    calls = []

    def replace(path, argv):
        calls.append((path, argv))
        raise Replaced

    monkeypatch.setattr(os, "execv", replace)
    return calls


def run_answer(tmp_path, capsys, *, code=0, flow="ask"):
    out, err = invoke(
        capsys, "-f", flow, "answer", "q",
        "--runs-dir", str(tmp_path / "runs"), code=code,
    )
    return out, " ".join(err.split())


def with_schema(schema, *, inputs='["answers"]'):
    return FLOW_TEXT.replace(HALT, HALT + schema).replace(
        'input = ["answers"]', f"input = {inputs}"
    )


def test_answers_reach_the_next_function(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ask_package(external_package)
    ask_start(tmp_path, capsys)
    typed(ACCEPT, "2", "t", "Titel")
    out, err = run_answer(tmp_path, capsys)
    assert saved(tmp_path) == {"answers": ANSWERS}
    assert json.loads(out)["state"] == "confirm"
    assert "1. accept" in err
    assert "2. again" in err
    assert "Frage 1 (finding): Satz unklar" in err
    assert "[review] Zitat" in err
    assert "[Datei] x (a:3)" in err
    assert "1. Kürzer" in err
    assert "2. Streichen" in err
    assert "Frage 2 (question): Welcher Titel?" in err
    assert err.count("Bleibt offen.") == 2


def test_event_effects_and_suggestion_refs_are_shown(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ref = {"origin": "Regel", "value": "kurz", "path": "b.md"}
    question = {**QUESTIONS[0], "suggestions": [
        {"text": "[red]Kürzer[/red]", "refs": [ref]},
    ]}
    flow = FLOW_TEXT.replace(
        'event = "again", target = "save"',
        'event = "again", target = "save", hint = "Noch einmal"',
    ).replace(', unanswered = "Bleibt offen."', "")
    ask_package(external_package, flow=flow, questions=[question])
    ask_start(tmp_path, capsys)
    typed(ACCEPT, "1")
    _, err = run_answer(tmp_path, capsys)
    assert "2. again: Noch einmal" in err
    assert "1. [red]Kürzer[/red] [Regel] kurz (b.md)" in err
    assert "Ohne Antwort" not in err


@pytest.mark.parametrize(("lines", "expected"), [
    (["", "t", "Titel"], ANSWERS[1:]),
    (["2", ""], ANSWERS[:1]),
    (["", " "], None),
])
def test_skipped_questions_are_left_out(
    external_package, tmp_path, capsys, typed,  # noqa: F811
    lines, expected,
):
    ask_package(external_package)
    ask_start(tmp_path, capsys)
    typed(ACCEPT, *lines)
    run_answer(tmp_path, capsys)
    assert saved(tmp_path) == {"answers": expected or []}
    record = RunStore(tmp_path / "runs", "q").load_record()
    sent = json.loads(record["data"]["resumptions"][-1]["answer"])
    assert sent == {"event": "accept"} | (
        {"answers": expected} if expected else {}
    )


def test_invalid_choices_are_asked_again(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ask_package(external_package)
    ask_start(tmp_path, capsys)
    typed(
        SECRET, "0", "3", "", ACCEPT,
        # Frage 1 erlaubt keinen eigenen Text, Frage 2 keinen leeren.
        SECRET, "3", "t", "2",
        SECRET, "1", "t", " ", "t", "Titel",
    )
    _, err = run_answer(tmp_path, capsys)
    assert saved(tmp_path) == {"answers": ANSWERS}
    assert SECRET not in err


@pytest.mark.parametrize("schema", [COUNT, COUNT_BY_REF])
def test_required_integer_is_asked_until_valid(
    external_package, tmp_path, capsys, typed, schema,  # noqa: F811
):
    ask_package(external_package, flow=with_schema(
        schema, inputs='["answers", "count"]'
    ))
    ask_start(tmp_path, capsys)
    typed(ACCEPT, SECRET, f'"{SECRET}"', "NaN", "3", "", "")
    _, err = run_answer(tmp_path, capsys)
    assert saved(tmp_path) == {"answers": [], "count": 3}
    assert "Antwort in ask.count: ungültiges JSON" in err
    assert "Antwort in ask.count: type" in err
    assert SECRET not in err
    assert "NaN" not in err


def test_field_required_by_one_event_is_asked_only_there(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ask_package(external_package, flow=with_schema(NOTE))
    ask_start(tmp_path, capsys)
    typed("2", "x", "123", "", "")
    _, err = run_answer(tmp_path, capsys)
    assert "Antwort in ask.note: minLength" in err
    data = RunStore(tmp_path / "runs", "q").load_record()["data"]
    assert data["note"] == "123"
    ask_resume(tmp_path, capsys, "more")
    typed(ACCEPT, "", "")
    _, err = run_answer(tmp_path, capsys)
    assert "note" not in err


def test_halt_without_questions(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ask_package(external_package)
    ask_start(tmp_path, capsys)
    ask_resume(tmp_path, capsys, "accept")
    typed("1")
    out, _ = run_answer(tmp_path, capsys)
    assert json.loads(out)["status"] == "finished"


@pytest.mark.parametrize("by_path", [False, True], ids=["name", "path"])
@pytest.mark.parametrize("renamed", [False, True], ids=["same", "old"])
def test_other_version_gets_the_finished_resume(
    external_package, tmp_path, capsys, typed,  # noqa: F811
    execv, monkeypatch, by_path, renamed,
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    root = make_version(tmp_path / "xdg/ki-dev", FIRST)
    path = ask_package(external_package)
    with monkeypatch.context() as version:
        version.setattr(sys, "prefix", str(root / "venv"))
        ask_start(tmp_path, capsys)
    if renamed:
        # Der Ablauf der aufrufenden Version kennt den Zustand nicht.
        ask_package(external_package, flow=FLOW_TEXT.replace(
            '"ask", event', '"other", event'
        ).replace('target = "ask"', 'target = "other"').replace(
            'id = "ask"', 'id = "other"'
        ))
    flow = os.path.relpath(path) if by_path else "ask"
    runs = str(tmp_path / "runs")
    before = run_files(tmp_path)
    typed(ACCEPT, "2", "t", "Titel")
    with pytest.raises(Replaced):
        run_answer(tmp_path, capsys, flow=flow)
    entry = str(root / "venv/bin/ki-dev")
    ((called, argv),) = execv
    assert called == entry
    assert argv[:6] == [entry, "-f", flow, "resume", "q", "--answer"]
    assert json.loads(argv[6]) == {
        "event": "accept", "answers": ANSWERS,
    }
    assert argv[7:] == ["--runs-dir", runs]
    assert run_files(tmp_path) == before


def test_missing_version_of_the_run_is_an_error(
    external_package, tmp_path, capsys, typed,  # noqa: F811
    execv, monkeypatch,
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    root = make_version(tmp_path / "xdg/ki-dev", FIRST)
    ask_package(external_package)
    with monkeypatch.context() as version:
        version.setattr(sys, "prefix", str(root / "venv"))
        ask_start(tmp_path, capsys)
    root.rename(tmp_path / "weg")
    typed(ACCEPT, "", "")
    _, err = run_answer(tmp_path, capsys, code=2)
    assert FIRST in err
    assert execv == []


def test_invalid_questions_end_the_command(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ask_package(external_package, questions=[
        {**QUESTIONS[0], "free_text": SECRET},
    ])
    ask_start(tmp_path, capsys)
    before = run_files(tmp_path)
    rest = typed(ACCEPT)
    out, err = run_answer(tmp_path, capsys, code=2)
    assert not out
    assert "Laufdaten.open_points.0.free_text: type" in err
    assert "resume q --answer" in err
    assert SECRET not in err
    assert list(rest) == [ACCEPT]
    assert run_files(tmp_path) == before


@pytest.mark.parametrize("lines", [
    [], [ACCEPT], [ACCEPT, "2", "t"],
    [KeyboardInterrupt()], [ACCEPT, KeyboardInterrupt()],
])
def test_end_of_input_leaves_the_run_unchanged(
    external_package, tmp_path, capsys, typed, lines,  # noqa: F811
):
    ask_package(external_package)
    ask_start(tmp_path, capsys)
    before = run_files(tmp_path)
    typed(*lines)
    out, err = run_answer(tmp_path, capsys, code=2)
    assert not out
    assert "resume q --answer" in err
    assert run_files(tmp_path) == before


def test_finished_run_takes_no_answer(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ask_package(external_package)
    ask_start(tmp_path, capsys)
    ask_resume(tmp_path, capsys, "accept")
    ask_resume(tmp_path, capsys, "accept")
    typed(ACCEPT)
    _, err = run_answer(tmp_path, capsys, code=2)
    assert err.endswith("Lauf q (finished) nimmt keine Antwort")


def test_running_run_takes_no_answer(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ask_package(external_package)
    ask_start(tmp_path, capsys)
    run = RunStore(tmp_path / "runs", "q")
    run.save_record({**run.load_record(), "status": "running"})
    typed(ACCEPT)
    with run.acquire_writer():
        _, err = run_answer(tmp_path, capsys, code=2)
    assert err.endswith("Lauf q (running) nimmt keine Antwort")


def test_stopped_run_names_the_next_command(
    tmp_path, stopped, typed,  # noqa: F811
):
    typed(ACCEPT)
    result = invoke_shipped(tmp_path, "answer", stopped.run_id)
    assert result.exit_code == 2
    text = " ".join(result.stderr.split())
    assert "Lauf r7 (stopped) nimmt keine Antwort" in text
    assert text.endswith("ki-dev -f implement resume r7")


def test_unknown_run_is_an_error(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ask_package(external_package)
    typed(ACCEPT)
    _, err = run_answer(tmp_path, capsys, code=2)
    assert "Lauf q: Datensatz fehlt" in err


def test_source_halt_is_rejected_before_the_dialog(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ask_package(external_package, flow=FLOW_TEXT.replace(
        'kinds = ["work"', 'kinds = ["source", "work"'
    ).replace(
        'id = "ask"\nkind = "work"', 'id = "ask"\nkind = "source"'
    ))
    ask_start(tmp_path, capsys)
    rest = typed(ACCEPT)
    _, err = run_answer(tmp_path, capsys, code=2)
    assert "Quellhalt" in err
    assert list(rest) == [ACCEPT]


def test_run_changed_during_the_dialog_gets_nothing(
    external_package, tmp_path, capsys, typed,  # noqa: F811
):
    ask_package(external_package)
    ask_start(tmp_path, capsys)

    def answered_elsewhere():
        # Zurück im selben Zustand: nur die Revision verrät es.
        ask_resume(tmp_path, capsys, "accept")
        ask_resume(tmp_path, capsys, "more")
        changed.append(run_files(tmp_path))
        return ""

    changed = []
    typed(ACCEPT, "2", answered_elsewhere)
    out, err = run_answer(tmp_path, capsys, code=2)
    assert not out
    assert "Lauf q inzwischen verändert, nichts gesendet" in err
    assert [run_files(tmp_path)] == changed
    assert ask_status(tmp_path, capsys)["state"] == "ask"
