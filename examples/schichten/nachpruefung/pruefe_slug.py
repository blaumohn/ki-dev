#!/usr/bin/env python3
"""Vollständige Nachprüfung für slugify(): Fälle, die kein Agent gesehen hat.

Aufruf:  python3 pruefe_slug.py PFAD/zu/slug.py
         git -C ../app show main:slug.py | python3 pruefe_slug.py -

Jeder Fall folgt aus genau den Regeln des Vorgangs. Die Datei liegt
außerhalb des Arbeits-Repos, damit weder Umsetzer noch Prüfer sie lesen.
"""

import importlib.util
import sys

A, B, C, X = "a" * 10, "b" * 10, "c" * 10, "x" * 31

# (Regel, Titel, erwarteter Slug)
FAELLE = [
    (1, "Hallo Welt", "hallo-welt"),
    (1, "Top 10 Tipps 2026", "top-10-tipps-2026"),
    (1, "foo_bar", "foo-bar"),
    (1, "Привет Welt", "welt"),
    (2, "Über uns", "ueber-uns"),
    (2, "ÄÖÜ", "aeoeue"),
    (2, "Straße", "strasse"),
    (2, "GROẞE FREIHEIT", "grosse-freiheit"),
    (2, "Größe ändern", "groesse-aendern"),
    (3, "Crème brûlée", "creme-brulee"),
    (3, "El Niño", "el-nino"),
    (3, "Café Müller", "cafe-mueller"),
    (3, "Ångström", "angstroem"),
    (4, "Fragen & Antworten", "fragen-und-antworten"),
    (4, "A&B", "a-und-b"),
    (4, "&", "und"),
    (4, "50% Rabatt", "50-prozent-rabatt"),
    (4, "10€ Gutschein", "10-euro-gutschein"),
    (4, "C++", "c-plus-plus"),
    (4, "Q&A+", "q-und-a-plus"),
    (5, "  --Hallo--  ", "hallo"),
    (5, "a  -  b", "a-b"),
    (5, "it's", "it-s"),
    (5, "Hallo, Welt!", "hallo-welt"),
    (5, "a.b/c", "a-b-c"),
    (6, "a" * 30, "a" * 30),
    (6, "a" * 31, "a" * 30),
    (6, f"{A} {B} {C}", f"{A}-{B}"),
    (6, f"{A} {B} cccccccc", f"{A}-{B}-cccccccc"),
    (6, "a" * 14 + " " + "b" * 15 + " c", "a" * 14 + "-" + "b" * 15),
    (6, "a" * 14 + " " + "b" * 14 + " cc", "a" * 14 + "-" + "b" * 14),
    (6, "ü" * 20, "ue" * 15),
    (7, "", "ohne-titel"),
    (7, "   ", "ohne-titel"),
    (7, "!!!", "ohne-titel"),
    (7, "---", "ohne-titel"),
    (7, "日本語", "ohne-titel"),
    (8, "admin", "admin-1"),
    (8, "Admin", "admin-1"),
    (8, "API!", "api-1"),
    (8, "Néu", "neu-1"),
    (8, "Neues", "neues"),
    (8, "api key", "api-key"),
    (8, "admin-1", "admin-1"),
    (8, f"Admin {X}", "admin-1"),
]

# Regel 10: kein str -> TypeError
KEIN_STR = [None, 42, b"abc", ["a"]]


def lade(pfad):
    if pfad == "-":  # Quelltext von der Standardeingabe, etwa aus `git show`
        raum = {}
        exec(compile(sys.stdin.read(), "slug.py", "exec"), raum)
        return raum["slugify"]
    spec = importlib.util.spec_from_file_location("slug_unter_pruefung", pfad)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul.slugify


def pruefe(slugify):
    """Liefert je Regel (bestanden, gesamt) und die Liste der Abweichungen."""
    zaehler, abweichungen = {}, []

    def merke(regel, ok, text):
        bestanden, gesamt = zaehler.get(regel, (0, 0))
        zaehler[regel] = (bestanden + ok, gesamt + 1)
        if not ok:
            abweichungen.append((regel, text))

    for regel, titel, soll in FAELLE:
        try:
            ist = slugify(titel)
        except Exception as fehler:  # noqa: BLE001
            ist = f"{type(fehler).__name__}"
        merke(regel, ist == soll, f"{titel!r}: erwartet {soll!r}, geliefert {ist!r}")

    for wert in KEIN_STR:
        try:
            ist = repr(slugify(wert))
        except TypeError:
            ist = None
        except Exception as fehler:  # noqa: BLE001
            ist = type(fehler).__name__
        merke(10, ist is None, f"{wert!r}: erwartet TypeError, geliefert {ist}")

    return zaehler, abweichungen


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    zaehler, abweichungen = pruefe(lade(argv[1]))
    bestanden = sum(b for b, _ in zaehler.values())
    gesamt = sum(g for _, g in zaehler.values())
    print(f"Nachprüfung slugify(): {bestanden} von {gesamt} Fällen bestanden")
    for regel in sorted(zaehler):
        b, g = zaehler[regel]
        print(f"  Regel {regel:>2}  {b} von {g}" + ("" if b == g else "  ✗"))
    for regel, text in abweichungen:
        print(f"  ✗ Regel {regel}: {text}")
    return 0 if not abweichungen else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
