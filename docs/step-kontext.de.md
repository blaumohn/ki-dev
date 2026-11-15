# Kontext und Grenzen

[Zur Übersicht](step.de.md)

## Grenze der Basisübergabe

Begrenzt wird nur die gerenderte Basis: Schritt/Reviewziel, Bead-ID und
-Titel, gemeinsame und Rollentexte, Epic-Hinweise, Quellenreferenzen,
Folgeschritthinweis und beim Sitzungsimport der Lesehinweis. Der gesonderte
Leitlinienblock und der Prüfbericht des Vorlaufs zählen nicht mit und bleiben
vollständig; die gesamte Ausgabe kann die Grenze daher überschreiten. Das ist
keine Tokenzusage, keine Summe von Bead-Feldern und keine zweite Definition der
Beads-Feldgrenzen.

**Grenze:** `[tool.ki-dev.handoff] base_max_chars` in `pyproject.toml`, eine
positive TOML-Ganzzahl (Standard 5000 bei fehlender Datei oder Angabe; dieses
Projekt setzt sie ausdrücklich). Gezählt werden Unicode-Zeichen des
tatsächlich ausgegebenen Basistexts einschließlich Leerzeichen,
Zeilenumbrüchen und des abschließenden Zeilenumbruchs. Gleich der Grenze ist
zulässig. `ki-dev config` zeigt den Ort.

**Übergröße:** Exit 2, stdout leer, nie gekürzt. Die Diagnose (höchstens 1000
Zeichen) nennt Ist und Grenze sowie die größten veränderlichen Anteile als
Feld- bzw. Referenzindex (`title`, `epic_context[0]`, `source_refs[1]`,
`Lesehinweis`) mit Zeichenzahl, nie deren Text; die vollständigen Quellen
bleiben im Bead. Rollen- und Gemeinsamtexte zählen mit, stehen aber nicht in
der Liste.

**Ungültige Konfiguration:** boolesche, Fließkomma-, Text- und Listenwerte,
Null und negative Zahlen, eine falsche Tabelle (`tool`, `ki-dev`,
`handoff` ist keine Tabelle) und defektes TOML oder Nicht-UTF-8 sind Exit 2;
eine nicht lesbare Datei ist Exit 1. Es gibt keinen stillen Ersatz.

**Zeitpunkt:**

- `ki-dev -f ABLAUF step …`: Die Konfiguration wird vor jeder `bd`-Anfrage
  gelesen. Geprüft wird die ausgegebene Übergabe, jede Folgenachricht
  eingeschlossen. Welche Übergabe ein beantworteter Zustand auslöst,
  zeigt erst der Ablauf: Läuft davor der Vorlauf, hat er bei Übergröße
  bereits gearbeitet (Exit 2, kein stdout, kein Rückbau).
- `map --agent … --session …`: Die Konfiguration wird vor Quellenablage und
  Beads-Anlage geprüft. Die endgültige Basis (mit Titel und Lesehinweis)
  steht erst nach der Quellenanlage fest. Ist sie zu lang, gibt es weder
  Übergabe noch Kürzung; Quelldatei und Quellen-Bead bleiben bestehen und
  werden beim erneuten Aufruf wiederverwendet. Kein Rückbau.

## Mitgelieferte Leitlinien

Die Formen hängen die geltenden Regeltexte aus den im Repo
deklarierten Quellen direkt an:
`ki-dev -f ABLAUF step` und `map --agent … --session …` die Regeln des Schritts,
`local` nur die allgemeinen Abschnitte (`common`). Der Agent muss Leitlinien weder suchen noch ihre
Phasenzuordnung selbst entscheiden; er wendet die mitgelieferten Texte an,
ohne ihre Quelldokumente erneut vollständig zu lesen.

**Quelle und Auswahl.** `.ki-dev/config.toml` deklariert unter
`[guidelines]` die geordnete Liste `sources` mit `yaml` und `document`.
Pfade gelten relativ zur Projektwurzel. ki-dev selbst deklariert
`docs/policies/programmierleitlinie.de.yaml`,
`docs/policies/technikleitlinie.de.yaml` und
`docs/policies/arbeitsregeln.de.yaml` (in dieser Reihenfolge). Die
Arbeitsregeln ersetzen den früheren Einstiegstext von `AGENTS.md`/`CLAUDE.md`:
Beads lesen, Rollenrechte („Manueller Handoff“), Sitzungsende, Python/pytest und
Verbrauchsmessung; sie stehen vollständig in `common` und erreichen jede
Sitzung. Jede Datei
enthält `title`, `permalink`, `sections` (geordnete Liste `{id, text}`, Text
als Markdown-Literalblock `|-`), `common` sowie `roles`. Jede
Rollenkennung hat die Form `<phase>.<turn>`; der Turn-Schlüssel stammt
aus `phase.template` des Ablaufs, etwa `implement.write` oder
`implement.review`. Der Lader erhält diese Kennung auch bei der
Expansion eines Musters. `roles` enthält je Kennung die ID-Liste
`sections` und optional `common`, das das gemeinsame `common` der
Quelle ersetzt.

Ausgewählt wird `common` plus `roles[ROLLE].sections`, in der
Reihenfolge der Abschnitte und je Quelle ohne doppelte IDs. Eine
Quelle ohne Eintrag für die Rolle trägt nichts bei. Rollen fremder
Phasen dürfen in derselben Quelle stehen; ein nicht deklarierter
Turn einer Phase des geladenen Ablaufs ist ein Vertragsfehler
(Exit 2, Datei und Feldpfad ohne Regeltext). Das frühere Feld
`stages` ist unbekannt und wird abgewiesen.

Die Zuordnung verringert die Geltung nicht: Allgemeine Regeln stehen
in `common`; `roles` ergänzen die Phasenschwerpunkte. Die Auswahl
folgt dem tatsächlich gerenderten Turn, auch bei Kantenübergaben,
unabhängig vom Zielzustand, Ablaufstart und von Review-Flags.

**Ausgabe.** Der Block `LEITLINIEN (mitgeliefert; …)` steht nach allen
Teilen der Basisübergabe: nach dem Hinweis für den Menschen, beim map-Import
nach dem Lesehinweis, bei der Build-Review nach dem `PRUEFBERICHT`. Jeder
Abschnitt beginnt mit `--- YAML-DATEI#ABSCHNITTS-ID ---`; Zeilenumbrüche,
Listen und Codeblöcke bleiben erhalten. Der Block ist ein gesondert
ausgewiesener Kontextblock wie der Prüfbericht: Er wird nie gekürzt und zählt
nicht zu einer Längengrenze der Basisübergabe. Die gesamte Ausgabe kann
deshalb deutlich länger sein als die Basisübergabe. Das ist keine
Tokenersparnis und keine Verbrauchszusage. Folgenachrichten in eine
bestehende Sitzung hängen keine Leitlinien erneut an; die Sitzungen haben
sie bereits erhalten.

**Fehler.** Die Quellen werden relativ zum aktuellen Verzeichnis geladen,
ohne Ersatzquelle, und vor Vorlauf, Quellenablage und Beads-Anlage geprüft.
Fehlende oder ungültige Repo-Konfiguration: Exit 1 mit Dateipfad,
Feldpfad und Beispielzeilen. `sources = []` liefert den ausdrücklichen
Hinweis „LEITLINIEN: keine (Repo deklariert keine Quellen)“. Ohne
Baustein `guidelines` wird die Konfiguration nicht gelesen.
Fehlende oder unlesbare Quelldatei: Exit 1. Kein UTF-8, ungültiges YAML oder
Vertragsverletzung (Typ, leerer Text, fehlendes oder unbekanntes Feld,
doppelte oder unbekannte Abschnitts-ID): Exit 2. Diagnosen nennen Datei,
Feldpfad und ggf. Zeile, nie Regeltexte.

**Pflegeweg.** Regeln nur in den YAML-Dateien ändern, dann
`./.venv/bin/python scripts/render-guidelines.py` ausführen. Das Skript
erzeugt daraus vollständig `docs/programmierleitlinie.de.md`,
`docs/technikleitlinie.de.md` und `docs/arbeitsregeln.de.md` (Frontmatter, Permalink, Überschriften und damit
Anker bleiben erhalten; eine Kopfzeile kennzeichnet die Seite als generiert).
`--check` schreibt nichts und endet bei Abweichung mit Exit 1. `handoff`
selbst erzeugt keine Dokumentationsdateien.

**Arbeit ohne `handoff`.** `AGENTS.md` und `CLAUDE.md` sind leer. Sitzungen
ohne Bead beginnen mit `ki-dev step local`; wer ganz ohne Übergabe arbeitet,
liest die erzeugten Seiten `docs/programmierleitlinie.de.md`,
`docs/technikleitlinie.de.md` und `docs/arbeitsregeln.de.md`; deren Inhalt ist
derselbe.

## `AGENTS.md`/`CLAUDE.md` leer und lokal geschützt

Die Einstiegstexte stehen nur noch in `docs/policies/*.de.yaml`; die beiden
Dateien sind im Repository leer. Git transportiert keinen Schreibschutz (kein
`0444` im Klon). Nach jedem frischen Klon einmal (das Skript braucht nur die
Standardbibliothek; vor dem Anlegen der Projekt-venv genügt ein beliebiges
Python 3, danach die venv wie sonst im Projekt):

```bash
./.venv/bin/python scripts/protect-agent-files.py          # chmod 0444, nur für leere Dateien
./.venv/bin/python scripts/protect-agent-files.py --check  # leer und schreibgeschützt? (Exit 1: nein)
```

Das Skript fasst nur diese zwei Dateien im Klon an, ruft keine Fremdprogramme
auf und ändert keine globale Konfiguration. Schutz aufheben:
`chmod u+w AGENTS.md CLAUDE.md`.

**Wirkung von `bd init`/`bd setup` (bd 1.3.0, geprüft in Wegwerfklons mit
eigenem `HOME`/`CODEX_HOME`, ohne `origin`, Git-Identität per Umgebung).**
Der Schreibschutz hält sie nicht auf:

- `bd setup codex` und `bd setup claude` schreiben den Beads-Block trotz `0444`
  in die Datei (Mode danach `0644`, nicht leer).
- `bd init --non-interactive --prefix P` (mit Hooks, ohne `--skip-agents`) tut
  dasselbe; die Meldung „open AGENTS.md: permission denied“ betrifft nur einen
  Teilschritt, die Datei wird dennoch neu geschrieben. Zusätzlich legt es
  `.claude/` und `.cursor/` an und committet selbst (`bd init: initialize
  beads issue tracking`), darin die wieder befüllten `AGENTS.md` und
  `CLAUDE.md`.
- `bd init --non-interactive --prefix P --skip-agents` lässt beide Dateien
  unverändert (leer, `0444`) und legt sie auch nicht in seinen Commit. Es
  committet trotzdem seine Änderungen an `.gitignore`, `.beads/.gitignore` und
  `.beads/hooks/*` und setzt lokal `core.hooksPath`; das gilt auch ohne
  Schreibschutz und ist hier nicht Gegenstand.
- Nicht geprüft: Wirkung der Beads-Git-Hooks nach späteren
  Checkouts/Merges auf diese Dateien.

Verwende daher `bd init --skip-agents` und starte `bd setup codex|claude` nicht
in diesem Klon. Ist es passiert, meldet `--check` die nicht leere Datei. Ohne Commit mit
`git checkout -- AGENTS.md CLAUDE.md` zurücksetzen; hat `bd init` sie schon
committet, aus dem Stand davor mit `git checkout COMMIT_VOR_INIT -- AGENTS.md
CLAUDE.md` wiederherstellen. Danach das Skript erneut ausführen. Auch mit
wieder befülltem Beads-Block gehen die Rollenrechte der Übergabe vor
(Abschnitt „Manueller Handoff“ der Arbeitsregeln).

## Grenzen

- `handoff` übernimmt weder `notes` noch `comments` noch vollständige
  `description`/`design`-Texte in die Ausgabe. Das filtert nur die Ausgabe: Es
  ist keine technische Zugriffssperre, die Agentensitzung kann den Bead selbst
  lesen.
- Kein Verbrauchsschutz: Der Befehl überwacht weder Kontext noch Kosten noch
  Kontingente und gibt keine Sicherheitsgarantie. Wie lange und wie viel ein
  Agent arbeitet, steuerst du in der jeweiligen Sitzung.
- Keine Schrittwahl, Statusverwaltung, Claims oder Schließungen und keine
  Agentenstarts.
- Nur Codex- und Claude-Sitzungen; keine Rekonstruktion von Resume-/Fork-
  Zweigen. Der Sitzungsstart (`started_at`) stammt nur aus Sitzungsdaten
  (Codex: `session_meta` dieser Sitzung; Claude: frühester vorhandener
  Zeitstempel ihrer Beiträge), nie aus Datei- oder Exportdatum. Fehlt er, bleibt die Anzeige
  möglich; ein datumsbasierter Export scheitert sichtbar.
