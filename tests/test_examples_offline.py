import shutil
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def run_examples(examples: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(examples / "pruefe_beispiele.py")],
        capture_output=True,
        text=True,
        check=False,
    )


def test_examples_offline():
    result = run_examples(EXAMPLES)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines()[-1] == "Alles wie erwartet."


@pytest.mark.parametrize("replacement", ["solution", "initial"])
def test_invalid_stumbling_version_fails(
    tmp_path: Path, replacement: str
):
    examples = tmp_path / "examples"
    shutil.copytree(
        EXAMPLES, examples, ignore=shutil.ignore_patterns("__pycache__")
    )
    schichten = examples / "schichten"
    source = (
        schichten / "fassungen" / "loesung.py"
        if replacement == "solution"
        else schichten / "repo" / "slug.py"
    )
    shutil.copyfile(source, schichten / "fassungen" / "stolper_leer.py")
    result = run_examples(examples)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FEHLER  stolper_leer.py" in result.stdout
