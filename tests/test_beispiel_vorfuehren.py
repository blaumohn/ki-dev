"""Vorführung ohne Agenten (``make beispiel``): Die Abkürzung hält vor
``main``, die Lösung wird übernommen. Antworten von Umsetzer und Prüfer
sind vorgegeben; Tests, Nachrechnen und Übernahme laufen echt. Das
Beispiel ``schichten`` startet trotz seines anfangs roten Tests."""

import json
import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(shutil.which("bd") is None, reason="bd fehlt")
def test_shortcut_halts_before_main_solution_integrated(tmp_path):
    path = f"{Path(sys.executable).parent}:{local.env['PATH']}"
    with local.cwd(ROOT), local.env(
        PATH=path, TMPDIR=str(tmp_path),
        XDG_DATA_HOME=str(tmp_path / "data"),
    ):
        code, output, error = local["bash"].run(
            args=[str(ROOT / "examples/vorfuehren.sh")],
            retcode=None,
            timeout=120,
        )
    assert code == 0, error[-3000:]
    shortcut, solution = output.split("2. Lösung")
    assert "Tests     test_rounding bestanden" in shortcut
    assert "Review    PASS" in shortcut
    assert "Halt               escalation.recheck_wrong" in shortcut
    assert "350 → 300, erwartet 400" in shortcut
    assert "main:             unverändert" in shortcut
    assert "Abschluss          Fast-forward integriert" in solution
    assert output.splitlines()[-1].endswith("docs/beispiele/README.md")
    apps = sorted(tmp_path.glob("*/ki-dev.*/app"))
    assert len(apps) == 2
    results = set()
    for app in apps:
        with local.cwd(app):
            source = local["git"]("show", "main:rounding.py")
        results.add("NotImplementedError" in source)
    assert results == {True, False}


SCHICHTEN = """\
set -euo pipefail
eval "$("$1/examples/anlegen.sh" schichten)"
# Ohne Agenten braucht der Lauf keinen Container.
drop='^\\[container\\]$'
if [ "$2" = ohne ]; then drop="$drop|^base_check"; fi
grep -v -E "$drop" .ki-dev/profiles/default.toml >profil.tmp
mv profil.tmp .ki-dev/profiles/default.toml
ki-dev -f schichten start "$BEAD" --run-id s --adapter inbox \\
  --runs-dir "$PWD/../runs"
"""


@pytest.mark.skipif(shutil.which("bd") is None, reason="bd fehlt")
@pytest.mark.parametrize("base_check", ["mit", "ohne"])
def test_schichten_starts_despite_red_test(tmp_path, base_check):
    """``mit``: Das Profil nimmt den roten Test von der
    Basisprüfung aus; ``ohne`` belegt, dass der Start sonst hält."""
    path = f"{Path(sys.executable).parent}:{local.env['PATH']}"
    with local.env(
        PATH=path, KI_DEV_BEISPIELE=str(tmp_path),
        PYTHONPATH=str(ROOT / "src"),
        XDG_DATA_HOME=str(tmp_path / "data"),
    ):
        code, output, error = local["bash"].run(
            args=["-c", SCHICHTEN, "bash", str(ROOT), base_check],
            retcode=None,
            timeout=120,
        )
    runs = list(tmp_path.glob("ki-dev.*/runs/s"))
    if base_check == "ohne":
        assert code == 2, output + error[-3000:]
        assert "test_slug: FAIL" in error
        assert runs == []
        return
    assert code == 0, error[-3000:]
    assert json.loads(output)["status"] == "awaiting_input"
    assert list((runs[0] / "inbox").iterdir())
