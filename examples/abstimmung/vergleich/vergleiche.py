#!/usr/bin/env python3
"""Verhaltensvergleich zweier Lösungen an denselben Eingaben.

Aufruf:  python3 vergleiche.py A/installments.py B/installments.py

Ruft split_amount() beider Dateien mit jeder Eingabe aus eingaben.py auf
und vergleicht Ergebnis oder Fehlerart. Rückgabewert 0: überall gleich.
Rückgabewert 1: strittige Eingaben; die kleinsten je Art werden gezeigt.

Vorlage für die Vergleichs-Operation des Ablaufs. Der Vergleich führt
Agentencode aus; im Ablauf gehört er deshalb in dieselbe Umgebung und
unter dieselben Zeitgrenzen wie die Tests.
"""

import importlib.util
import pathlib
import sys

FUNKTION = "split_amount"
HIER = pathlib.Path(__file__).resolve().parent


def lade(pfad, name):
    spec = importlib.util.spec_from_file_location(name, pfad)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


def verhalten(funktion, argumente):
    """Ergebnis als Text, bei einem Fehler nur dessen Art."""
    try:
        return repr(funktion(*argumente))
    except Exception as fehler:  # noqa: BLE001
        return type(fehler).__name__


def art(text):
    return "Fehler" if text.isidentifier() else "Wert"


def vergleiche(pfad_a, pfad_b, eingaben):
    a = getattr(lade(pfad_a, "loesung_a"), FUNKTION)
    b = getattr(lade(pfad_b, "loesung_b"), FUNKTION)
    gesamt, strittig = 0, []
    for argumente in eingaben:
        gesamt += 1
        va, vb = verhalten(a, argumente), verhalten(b, argumente)
        if va != vb:
            strittig.append((argumente, va, vb))
    return gesamt, strittig


def bericht(gesamt, strittig, je_art=2):
    zeilen = [
        f"Vergleich {FUNKTION}(): {gesamt} Eingaben, "
        f"{gesamt - len(strittig)} gleich, {len(strittig)} strittig"
    ]
    gezeigt = {}
    for argumente, va, vb in sorted(
        strittig, key=lambda s: (sum(abs(x) for x in s[0]), s[0])
    ):
        schluessel = (art(va), art(vb), argumente[0] < 0)
        if gezeigt.get(schluessel, 0) < je_art:
            gezeigt[schluessel] = gezeigt.get(schluessel, 0) + 1
            aufruf = f"{FUNKTION}{argumente}"
            zeilen.append(f"  {aufruf:<24} A: {va:<18} B: {vb}")
    return "\n".join(zeilen)


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    eingaben = lade(HIER / "eingaben.py", "eingaben").eingaben()
    gesamt, strittig = vergleiche(argv[1], argv[2], eingaben)
    print(bericht(gesamt, strittig))
    return 1 if strittig else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
