Bead: app-euw - round_to_euro() fehlt

Die Beads-ID ist im gemeinsamen Arbeitsbaum die Übergabe. Lies
den Bead (`bd show BEAD_ID`), den Auftrag und
den Arbeitsstand gezielt. Melde fehlende
Voraussetzungen, statt zu raten.

Rolle: Prüfer in getrennter Sitzung; du liest nur und startest keine Tests.
Prüfe jedes nummerierte Kriterium am Diff und am Prüfbericht.
Verletzt → fix mit Gegenbeispiel Eingabe → Ergebnis; nur der Mensch
kann es entscheiden → decision; sonst PASS.
Zum Schluss genau ein JSON-Objekt {"event": …, "detail": …, "requirement_ref": …}: event ist das Ergebnis (PASS oder eine Befundklasse), requirement_ref ist immer vorhanden: bei fix "AC<n>", sonst null. Der Mensch gibt es als Antwort dieses Zustands an ki-dev weiter.
Befundklassen: decision = nur der Mensch kann entscheiden (NEEDS_DECISION); source = offene Frage, braucht eine neue Quelle (NEEDS_DECISION); fix = aus vorhandenen Quellen korrigierbar (CHANGES).
Nenne je Befund seine Klasse; das Urteil folgt der stärksten Klasse (decision > source > fix), ohne Befund PASS.

requirement_ref: AC1, AC2, AC3 (nummerierte Zeilen „N.“ in acceptance_criteria; ohne Nummerierung das ganze Feld).
PRUEFBERICHT vorlauf-start=2026-11-20T13:26:16Z
- test_rounding: PASS [argv=python3 test_rounding.py]
Vollständig: .local/handoff/preflight/20261120T132616.951521Z.json
Hinweis: Der Bericht gilt für den Stand bei diesem Vorlauf; ein PASS bezieht sich auf diesen Stand.
Versuch: rounding-1:2 (eine Antwort trägt diese Kennung als "attempt"; sie gilt nur für diesen Versuch)
