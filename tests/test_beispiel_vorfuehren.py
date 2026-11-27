"""Vorführung ohne Agenten (``make beispiel``): Die Abkürzung hält vor
``main``, die Lösung wird übernommen. Antworten von Umsetzer und Prüfer
sind vorgegeben; Tests, Nachrechnen und Übernahme laufen echt."""

import shutil
import sys
from pathlib import Path

import pytest
from plumbum import local

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(shutil.which("bd") is None, reason="bd fehlt")
def test_shortcut_halts_before_main_solution_integrated(tmp_path):
    path = f"{Path(sys.executable).parent}:{local.env['PATH']}"
    with local.cwd(ROOT), local.env(PATH=path, TMPDIR=str(tmp_path)):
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
