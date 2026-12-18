"""Prüfer ohne Folge und Fragen an den Menschen (ki-dev-ablauf-s591)."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from ki_dev.cli import app, main
from ki_dev.flow.consequence import (
    HumanQuestion,
    ReviewWithoutConsequence,
    human_questions,
    reviews_without_consequence,
    warning_text,
)
from ki_dev.flow.diagram import render_mermaid
from ki_dev.flow.model import FlowError, load_flow, load_flow_file

ROOT = Path(__file__).parent.parent
FLOW_FILES = sorted(
    [
        *(ROOT / "src/ki_dev/flow").glob("*.toml"),
        *(ROOT / "workflows").glob("*/*.toml"),
    ]
)
WARNING = "Prüfer ohne Folge:"

FLOW = """\
name = "letters"
ops = "./letters"

[roles.author]
beads = "none"
worktree = "write"
{author}

[roles.reader]
beads = "none"
worktree = "read"
purpose = "review"
{reader}

[vocabulary]
kinds = ["task", "machine", "wait", "final"]

[op.evaluate]
do = "evaluate"
input = ["{field}"]
output = {{}}
events = ["done"]

[state.draft]
kind = "task"
operation = [{{ do = "turn", template = "draft", role = "author" }}]

[state.check]
kind = "task"
operation = [{{ do = "turn", template = "check", role = "reader" }}]
answer_schema = {{ properties = {{ notes = {{ type = "string" }} }} }}

[state.result]
kind = "machine"
operation = [{{ do = "evaluate" }}]

[state.relay]
kind = "machine"

[state.approval]
kind = "wait"

[state.finished]
kind = "final"

[statechart.states.draft]
initial = true
transitions = [{{ event = "done", target = "check" }}]

[statechart.states.check]
transitions = [
{check}
]

[statechart.states.result]
transitions = [
{result}
]

[statechart.states.relay]
transitions = [{{ event = "done", target = "{relay}" }}]

[statechart.states.approval]
transitions = [
  {{ event = "accept", target = "finished" }},
  {{ event = "again", target = "relay" }},
]

[statechart.states.finished]
final = true
"""

OPS = """\
import typer


def commands(flow, path):
    app = typer.Typer()

    @app.command("start")
    def start():
        print("gestartet")
        raise typer.Exit(3)

    @app.command("other")
    def other():
        pass

    return app
"""

BASE = (
    ("done", "approval"),
    ("gave_up", "approval"),
    ("rejected", "check"),
)


@pytest.fixture
def write_flow(tmp_path):
    """Ablaufdatei draft → check → result mit den Kanten ``result``
    und ``check`` (Ereignis, Ziel[, Wächter])."""
    templates = tmp_path / "templates/letters"
    templates.mkdir(parents=True)
    for name in ("draft", "check"):
        (templates / f"{name}.txt").write_text("Auftrag")
    (tmp_path / "letters.py").write_text(OPS)

    def write(
        result=BASE, *, relay="draft", field="notes", author="",
        reader="", check=(("done", "result"),),
    ):
        path = tmp_path / "letters.toml"
        path.write_text(
            FLOW.format(
                result="\n".join(_edge(*edge) for edge in result),
                check="\n".join(_edge(*edge) for edge in check),
                relay=relay, field=field, author=author, reader=reader,
            )
        )
        return path

    return write


def _edge(event, target, cond=None):
    guard = f', cond = "{cond}"' if cond else ""
    return f'  {{ event = "{event}", target = "{target}"{guard} }},'


def _findings(path):
    return reviews_without_consequence(load_flow_file(path))


@pytest.mark.parametrize("gave_up", ["approval", "check"])
def test_only_human_halt_or_return_is_one_finding(write_flow, gave_up):
    path = write_flow(
        [("done", "approval"), ("gave_up", gave_up),
         ("rejected", "check")]
    )
    finding = ReviewWithoutConsequence("reader", "check", ("result",))
    assert _findings(path) == (finding,)
    text = warning_text(finding)
    assert text.startswith(WARNING)
    for part in (
        "reader", "check", "result",
        "[roles.reader] without_consequence",
    ):
        assert part in text


def test_return_through_automatic_state_does_not_count(write_flow):
    path = write_flow(
        [("done", "approval"), ("rejected", "relay")], relay="check"
    )
    assert len(_findings(path)) == 1


@pytest.mark.parametrize("target", ["draft", "relay"])
def test_correction_is_a_consequence(write_flow, target):
    assert _findings(write_flow([*BASE, ("fix", target)])) == ()


def test_human_halt_on_some_exits_is_a_consequence(write_flow):
    path = write_flow(
        [("done", "approval"), ("gave_up", "finished"),
         ("rejected", "check")]
    )
    assert _findings(path) == ()


def test_guards_split_one_event_into_a_consequence(write_flow):
    path = write_flow([("done", "draft", "open"), ("done", "approval")])
    assert _findings(path) == ()


def test_guards_at_the_reviewer_itself_are_a_consequence(write_flow):
    path = write_flow(
        field="other",
        check=[
            ("done", "draft", "open"),
            ("done", "approval", "ready"),
            ("done", "result"),
        ],
    )
    assert _findings(path) == ()


def test_guards_to_one_target_leave_the_evaluation_to_it(write_flow):
    check = [("done", "result", "open"), ("done", "result")]
    finding = ReviewWithoutConsequence("reader", "check", ("result",))
    assert _findings(write_flow(check=check)) == (finding,)


def test_missing_evaluation_is_a_finding(write_flow):
    path = write_flow([*BASE, ("fix", "draft")], field="other")
    finding = ReviewWithoutConsequence("reader", "check", ())
    assert _findings(path) == (finding,)
    text = warning_text(finding)
    assert "kein Zustand wertet das Ergebnis aus" in text


def test_reason_silences_the_role(write_flow):
    path = write_flow(reader='without_consequence = "nur Protokoll"')
    assert _findings(path) == ()


@pytest.mark.parametrize("reason", ["", "  ", "\\n\\t"])
def test_blank_reason_is_a_load_error(write_flow, reason):
    path = write_flow(reader=f'without_consequence = "{reason}"')
    with pytest.raises(FlowError, match=r"roles\.reader"):
        load_flow_file(path)


@pytest.mark.parametrize("purpose", ["", 'purpose = "implementation"'])
def test_reason_without_review_is_a_load_error(write_flow, purpose):
    path = write_flow(
        author=f'{purpose}\nwithout_consequence = "Grund"'
    )
    with pytest.raises(FlowError, match=r"roles\.author"):
        load_flow_file(path)


@pytest.mark.parametrize(
    "path", FLOW_FILES, ids=lambda path: path.stem
)
def test_repository_flows_have_no_finding(path):
    assert _findings(path) == ()


def test_start_warns_and_keeps_exit_code(write_flow, capsys):
    for reader, count in (
        ("", 1), ('without_consequence = "nur Protokoll"', 0),
    ):
        path = write_flow(reader=reader)
        with pytest.raises(SystemExit) as stopped:
            main(["-f", str(path), "start"])
        assert stopped.value.code == 3
        output = capsys.readouterr()
        assert output.out == "gestartet\n"
        lines = output.err.splitlines()
        assert lines[0].startswith("Ablauf: ")
        assert len(lines) == 1 + count
        assert all(line.startswith(WARNING) for line in lines[1:])
        assert all("[roles.reader]" in line for line in lines[1:])


def test_show_external_file_keeps_findings_off_stdout(write_flow):
    path = write_flow()
    result = CliRunner().invoke(app, ["flow", "show", str(path)])
    assert result.exit_code == 0
    assert result.stdout == render_mermaid(load_flow_file(path))
    assert result.stderr.startswith(WARNING)
    assert len(result.stderr.splitlines()) == 1


def test_questions_of_map():
    result = CliRunner().invoke(app, ["flow", "questions", "map"])
    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    assert "worker: map → map.blocked" in lines
    assert "review: map.review → map.decision, source" in lines
    assert HumanQuestion(
        "review", "map.review", ("map.decision", "source")
    ) in human_questions(load_flow("map"))


def test_questions_without_human_halt(write_flow):
    path = write_flow([("done", "finished")])
    result = CliRunner().invoke(app, ["flow", "questions", str(path)])
    assert result.exit_code == 0
    assert result.stdout == "Keine Rolle fragt den Menschen.\n"


@pytest.mark.parametrize("command", ["questions", "show"])
def test_unknown_flow_exits_2_with_message(command):
    result = CliRunner().invoke(app, ["flow", command, "unbekannt"])
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Ablauf unbekannt nicht gefunden" in result.stderr
