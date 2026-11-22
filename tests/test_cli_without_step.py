"""Der entfernte Befehl fehlt im CLI und in den Begleittexten."""

import re
from pathlib import Path

import pytest

from ki_dev.cli import main

SOURCE = Path(__file__).resolve().parents[1] / "src" / "ki_dev"
COMMAND_REFERENCE = re.compile(
    r"\bki-dev(?:\s+(?:-f|--file)\s+\S+)?\s+step\b"
    r"|\bstep(?:-Aufruf|\s+\((?:Vorlauf|Rückmeldung)\))"
    r"|\bfür step\b"
)


@pytest.mark.parametrize(
    "args", [["--help"], ["-f", "implement", "--help"]]
)
def test_help_does_not_list_step(tmp_path, monkeypatch, capsys, args):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KI_DEV_FLOW_PATH", raising=False)
    with pytest.raises(SystemExit) as caught:
        main(args)
    assert caught.value.code == 0
    assert not re.search(r"\bstep\b", capsys.readouterr().out)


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
    hits = []
    for path in SOURCE.rglob("*"):
        if path.suffix in {".md", ".py", ".toml", ".txt"}:
            for line_no, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1
            ):
                if COMMAND_REFERENCE.search(line):
                    hits.append((path.relative_to(SOURCE), line_no))
    assert sorted(hits) == []
