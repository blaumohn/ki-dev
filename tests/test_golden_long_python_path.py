"""Golden-Vergleich der Rollenübergaben mit langem Interpreterpfad."""

import shutil
import sys

import pytest

from tests import test_runner_guidelines_golden as golden

project_fixture = golden.project


@pytest.mark.parametrize("changed_expected", [False, True])
def test_role_handoffs_with_long_python_path(
    tmp_path, tmp_path_factory, project_fixture, monkeypatch, capsys,
    changed_expected,
):
    interpreter_dir = tmp_path_factory.mktemp("interpreter") / (
        "lang" * 30
    )
    interpreter_dir.mkdir()
    interpreter = interpreter_dir / "python"
    interpreter.symlink_to(sys.executable)
    assert len(str(interpreter)) > 100
    monkeypatch.setattr(sys, "executable", str(interpreter))
    monkeypatch.delenv("UPDATE_GOLDEN", raising=False)

    if changed_expected:
        copies = tmp_path / "goldens"
        shutil.copytree(golden.GOLDEN, copies)
        worker = copies / "implement-worker.txt"
        worker.write_text(
            worker.read_text(encoding="utf-8") + "Abweichung\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(golden, "GOLDEN", copies)
        with pytest.raises(AssertionError, match="Abweichung"):
            golden.test_role_handoffs_match_goldens(
                tmp_path, project_fixture, monkeypatch, capsys
            )
    else:
        golden.test_role_handoffs_match_goldens(
            tmp_path, project_fixture, monkeypatch, capsys
        )
