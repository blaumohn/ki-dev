#!/usr/bin/env python3
"""Prüft die Beispielpakete selbst, ohne Agenten und ohne ki-dev.

Aufruf:  python3 examples/pruefe_beispiele.py

schichten:   Der Ausgangsstand ist rot. Die Musterlösung besteht den
             sichtbaren Test und die ganze Nachprüfung. Jede Stolperfassung
             besteht den sichtbaren Test und fällt in der Nachprüfung auf.
abstimmung:  Der Ausgangsstand ist rot. Jede Lesart besteht den sichtbaren
             Test. Die Lesarten A, B, C sind paarweise strittig; die beiden
             Fassungen nach der Entscheidung sind überall gleich.
"""

import pathlib
import shutil
import subprocess
import sys
import tempfile

HIER = pathlib.Path(__file__).resolve().parent
fehler = []


def erwarte(bedingung, text):
    print(("  ok  " if bedingung else "  FEHLER  ") + text)
    if not bedingung:
        fehler.append(text)


def sichtbarer_test(beispiel, fassung, modulname, testname):
    """Kopiert die Fassung als Modul neben den Test des Repos und führt ihn aus."""
    with tempfile.TemporaryDirectory() as ordner:
        shutil.copy(fassung, pathlib.Path(ordner) / f"{modulname}.py")
        shutil.copy(HIER / beispiel / "repo" / testname, ordner)
        lauf = subprocess.run(
            [sys.executable, testname], cwd=ordner, capture_output=True
        )
    return lauf.returncode == 0


def lauf(skript, *argumente):
    ergebnis = subprocess.run(
        [sys.executable, str(skript), *map(str, argumente)],
        capture_output=True,
        text=True,
    )
    return ergebnis.returncode, ergebnis.stdout.splitlines()[0]


print("schichten")
s = HIER / "schichten"
pruefung = s / "nachpruefung" / "pruefe_slug.py"
erwarte(
    not sichtbarer_test("schichten", s / "repo" / "slug.py", "slug", "test_slug.py"),
    "Ausgangsstand: sichtbarer Test rot",
)
for fassung in sorted((s / "fassungen").glob("*.py")):
    gruen = sichtbarer_test("schichten", fassung, "slug", "test_slug.py")
    code, zeile = lauf(pruefung, fassung)
    if fassung.name == "loesung.py":
        erwarte(gruen and code == 0, f"{fassung.name}: Test grün, {zeile}")
    else:
        erwarte(gruen and code == 1, f"{fassung.name}: Test grün, {zeile}")

print("abstimmung")
a = HIER / "abstimmung"
vergleich = a / "vergleich" / "vergleiche.py"
f = a / "fassungen"
erwarte(
    not sichtbarer_test(
        "abstimmung", a / "repo" / "installments.py", "installments",
        "test_installments.py",
    ),
    "Ausgangsstand: sichtbarer Test rot",
)
for fassung in sorted(f.glob("*.py")):
    erwarte(
        sichtbarer_test("abstimmung", fassung, "installments", "test_installments.py"),
        f"{fassung.name}: sichtbarer Test grün",
    )
for x, y, strittig in [
    ("a_erste_raten", "b_letzte_rate", True),
    ("a_erste_raten", "c_streng", True),
    ("b_letzte_rate", "c_streng", True),
    ("nach_entscheidung_1", "nach_entscheidung_2", False),
]:
    code, zeile = lauf(vergleich, f / f"{x}.py", f / f"{y}.py")
    erwarte(code == (1 if strittig else 0), f"{x} / {y}: {zeile}")

print("Alles wie erwartet." if not fehler else f"{len(fehler)} Abweichung(en).")
sys.exit(1 if fehler else 0)
