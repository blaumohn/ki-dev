"""Der entfernte Befehl fehlt im CLI und in den Begleittexten."""

import ast
import re
from pathlib import Path

import pytest

from ki_dev.cli import main

SOURCE = Path(__file__).resolve().parents[1] / "src"
STEP_WORD = re.compile(r"\bstep\b", re.IGNORECASE)
WHITESPACE = re.compile(r"\s")


@pytest.mark.parametrize(
    "args", [["--help"], ["-f", "implement", "--help"]]
)
def test_help_does_not_list_step(tmp_path, monkeypatch, capsys, args):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KI_DEV_FLOW_PATH", raising=False)
    with pytest.raises(SystemExit) as caught:
        main(args)
    assert caught.value.code == 0
    assert not STEP_WORD.search(capsys.readouterr().out)


@pytest.mark.parametrize(
    "args", [["step"], ["-f", "implement", "step", "X", "Y"]]
)
def test_removed_command_fails_without_traceback(
    tmp_path, monkeypatch, capsys, args,
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KI_DEV_FLOW_PATH", raising=False)
    with pytest.raises(SystemExit) as caught:
        main(args)
    assert caught.value.code != 0
    out, err = capsys.readouterr()
    assert "Traceback" not in out + err


def test_source_texts_do_not_refer_to_removed_command():
    hits = [
        (path.relative_to(SOURCE), line_no)
        for path in SOURCE.rglob("*.py")
        for line_no in _step_mentions(path.read_text(encoding="utf-8"))
    ]
    assert sorted(hits) == []


@pytest.mark.parametrize(
    ("value", "hits"),
    [
        ("die step-Übergabe", {1}),
        ("die STEP-Übergabe", {1}),
        ("die next_step-Übergabe", set()),
        ("step", set()),
        ("step:git:x", set()),
    ],
)
def test_step_detection_in_string_constants(value, hits):
    assert _step_mentions(f"text = {value!r}") == hits


def _step_mentions(source: str) -> set[int]:
    return {
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and WHITESPACE.search(node.value)
        and STEP_WORD.search(node.value)
    }
