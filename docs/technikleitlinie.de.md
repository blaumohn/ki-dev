---
layout: page
title: Technikleitlinie für ki-dev
permalink: /de/policies/technikleitlinie/
---
<!-- Generiert aus .ki-dev/leitlinien/technikleitlinie.de.yaml mit scripts/render-guidelines.py; Änderungen dort vornehmen. -->

Diese projektweite Leitlinie konkretisiert die
[Architektur- und Programmierleitlinien](programmierleitlinie.de.md).
Sie ist bei Planung, Materialisierung, Umsetzung und Review zu berücksichtigen
und gilt für neue und
fachlich geänderte Validierungs- und Prozessgrenzen sowie Abläufe. Bestehende Abweichungen
sind keine Vorbilder; ihre Migration erfolgt im passenden Auftrag, ohne
unbeteiligten Code nebenbei umzubauen.

## Sprache von Code und Daten

- Englisch: Paket-, Modul- und Dateinamen, Bezeichner, Schlüssel und
  IDs in Ablauf- und Konfigurationsdaten (Zustände, Ereignisse,
  Wächter, Aktionen, Arten).
- Deutsch: Doku, Beads, Commits, Kommentare, Docstrings und Texte für
  Menschen (Hinweise, Prompttexte, Fehlermeldungen).
- Umbenennen ersetzt den alten Namen überall zugleich; keine Aliasse
  oder Übergangsnamen.

**Beispiel:** Die Kante `implement.review --fix--> implement.correction`
trägt den Hinweis „Befunde an den Umsetzer (implementer)“.

## Gemeinsame Validierungssprache

- JSON Schema mit der vorhandenen Python-Bibliothek `jsonschema` verwenden;
  im Projekt ist `Draft202012Validator` das bestehende Muster.
- Geprüft werden auch Python-Dictionaries und Listen im Speicher. JSON lesen
  oder schreiben ist dafür keine Voraussetzung; Parsing und Validierung
  bleiben getrennte Schritte.
- Schemata bei der fachlich zuständigen Komponente bündeln und gemeinsame
  Regeln wiederverwenden. Keine zentrale Sammlung unabhängiger Fachschemata
  und keine eigene Validierungs-DSL aufbauen.
- Optionale Felder dürfen fehlen. Vorhandene Werte müssen ihren Vertrag
  erfüllen; `null`, falsche Typen und Leertexte sind nur erlaubt, wenn der
  Vertrag das ausdrücklich vorsieht. Unbekannte Felder je Vertrag behandeln.
- Validierungsfehler an der zuständigen Grenze in bereinigte Diagnosen mit
  Feldpfad übersetzen; keine ungefilterten Validator-Meldungen mit Rohwerten.

**Beispiel:** Ein optionales `handoff` erhält `type: object`; ein enthaltenes
`parent_context` erhält `type: string`, `minLength: 1`, ein `maxLength` und
das Muster `\S` (mindestens ein Nicht-Leerraumzeichen). Die Grenze wird
einmal im zuständigen Vertrag definiert
(`src/ki_dev/ops/context/contract.py`). Am eigenen Vorgang sind `handoff`
und `parent_context` optional: `{}` ist als fehlende optionale Angabe
erlaubt, `{"handoff": 7}` wird am Feld `handoff` abgelehnt. An
Eltern-Vorgängen ist `parent_context` Pflicht.

Graphzyklen und andere Beziehungen außerhalb des Schemas prüfen benannte
Funktionen. Das ergänzt die gemeinsame Validierung, ohne deren Typ- und
Feldregeln nochmals zu implementieren.

## Externe Prozesse

- Externe Programme über Plumbum starten. Prozessmechanik gehört an benannte
  I/O-Grenzen; fachlicher Kerncode erhält normalisierte Daten.
- Argumente getrennt übergeben, keine zusammengesetzten Shell-Befehle.
  Arbeitsverzeichnis, Zeitgrenze und erwartete Exitcodes ausdrücklich festlegen.
- Startfehler, Timeout und fehlerhaften Exitstatus sichtbar unterscheiden.
  Prozessausgaben nicht ungefiltert in Diagnosen übernehmen.
- Vorhandene Prozesshelfer nur wiederverwenden, wenn ihre Ein-/Ausgabe- und
  Fehlerverträge passen; keine Kopplung unabhängiger Fachmodule erzwingen.

**Beispiel:** `bd --readonly show BEAD_ID --json` wird am Beads-Adapter über
Plumbum mit getrennten Argumenten, angegebenem Arbeitsverzeichnis und
10 Sekunden Frist gestartet. Der Kern erhält den normalisierten Bead.

## Abläufe als Daten

- Zustände, Übergänge, Wiederholungsgrenzen und Halt stehen in einem
  Ablauf unter `src/ki_dev/flow/*.toml`, nicht in Verzweigungen des
  Ausführers. Eine Schleife ist eine Rückkante mit Wächter und zählender
  Aktion, keine eigene Komponente oder Schicht.
- Der Ausführer implementiert nur benannte Wächter, Aktionen und
  Operationen (Methoden einer Ops-Klasse); `ki_dev.fsm.bind` prüft beim
  Laden, dass Ablauf und Code dasselbe Vokabular kennen. Agenten liefern
  Ereignisse und Laufdaten, wählen aber nie selbst eine Kante.
- Inhaltliche Entscheidungen (CHANGES → neue Runde, Rundenlimit,
  Entscheidung des Menschen) gehören in den Ablauf, technische
  (Prozess abgestürzt, Kontextgrenze) in den Ausführer.
- Schichtrichtung: Ablauf kennt weder Ausführer noch Adapter, Adapter
  kennen keinen Ablauf (`tests/test_schichten.py`).
- Gerüst: Das Gerüst (`runner/`, `ops/`, `handoff/`, Adapter,
  Executoren) ist Mechanik und kennt keine Rollen- und Phasennamen
  wie `implement`, `map` oder `worker`; sie stehen nur als Daten im
  Ablauf. Den Paketbau regelt die Leitlinie
  [Ablaufentwurf](ablaufentwurf.de.md).
  Die Übergabeanbindung (`handoff/package.py`) kennt weder
  Zustandsarten und Ereignisse eines Musters noch die Deutung der
  Antworten und den Katalog; sie liefern die Ops
  des Pakets (`ops` des Ablaufs, beim Review-Muster einmal im
  Katalog: `flow_ops/review`). Gemeinsame Teile (Muster,
  Vokabular, Bausteine der Übergaben) liegen einmal im
  Gerüst-Katalog. Der Schichtentest prüft die Grenze an den
  Literalen.
- Ein Zustandsmodell: Zustände und Kanten stehen im nativen Format von
  python-statemachine (`[statechart]` der Ablaufdatei, bei Mustern
  daraus erzeugt); Kantenwahl, History und `raise` übernimmt die
  Bibliothek, kein eigener Interpreter. Diagramme erzeugt
  `ki-dev flow show`. Daneben hat nur das Gerüst eine Maschine
  (`runner/run.toml`, Regionen `operation` und `halt`); den Ablauf
  setzt es als Region `ablauf` ein, ohne seine Phasennamen zu kennen.
- Ein Vokabular: Review-Antworten nennen ein Ereignis des Ablaufs
  (`PASS` oder eine Befundklasse); das Urteil steht in
  `finding_class`, nicht im Code.
- Muster (`flow/pattern.py`): Ablaufdaten enthalten Namen und
  Struktur, keine Ausdrücke in Strings (`"new@first"`, `"a|b"`);
  dafür gibt es Tabellen und Namen. Ein neuer Schalter in einem
  Muster wird ein neues Muster (z. B. `write_review_preflight` in
  `review_preflight.toml` mit `extends = "review_core"`), kein
  Bedingungsfeld.

**Beispiel:** Im Muster `review_core` (`review.toml`) löst der Wächter
`!rounds_left` beim Ereignis `fix` im Zustand `review` die Eskalation
`changes_rounds_exhausted` aus.

## Wirkorte

Wirkorte belegt der [Systementwurf](systementwurf.de.md)
(`docs/systementwurf.de.md`); er nennt je Teil die ausführende Stelle.

## Ausnahmen

Abweichende Werkzeuge benötigen eine konkrete technische Begründung an der
betroffenen Grenze und einen Verweis aus dieser Leitlinie. Bequemlichkeit
oder ein bestehender abweichender Aufruf begründen keine neue Ausnahme.

Bestehende Ausnahmen:

- **Pager von `ki-dev session show --pager`** (`session_output.py`):
  Rich `Console.pager()` über `pydoc.pager`, das `$MANPAGER` bzw.
  `$PAGER` über die Shell startet. Technische Begründung: `pydoc`
  bringt die Pagerauswahl (`$MANPAGER`/`$PAGER`, sonst `less` oder
  `more`), die Rückfallebene ohne Terminal und die Behandlung von
  Strg-C ohne verbleibenden Rohmodus des Terminals bereits mit; ein
  eigener Plumbum-Pager würde das nachbauen. `PAGER` ist Konfiguration
  des eigenen Terminals, keine fremde Eingabe. Entscheidung des
  Menschen vom 2026-10-07. Folge: Start- und Exitfehler des Pagers meldet
  die Shell, nicht `ki-dev`; umgeleitete Ausgabe startet keinen Pager.
- **Mermaid-Diagramme der Abläufe** (`flow/diagram.py`) statt
  `statemachine.contrib.diagram`. Technische Begründung: Die
  Bibliothek beschriftet Kanten mit aufbereiteten Namen („Pass“ statt
  `PASS`, gegen „Ein Vokabular“), fasst gleichgerichtete Kanten mit
  verschiedenen Wächtern zu einer zusammen und zeigt weder Aktionen
  noch Eskalationen; eine Sicht ohne Eskalationskanten bietet sie
  nicht. `diagram.py` liest die aus `[statechart]` abgeleitete Sicht und
  bleibt damit aus der einen Quelle erzeugt. Entscheidung in der
  Umsetzung von `ki-dev-ablauf-9cn` vom 2026-10-11 (vom Menschen
  übertragen).
- **Übergabe von `resume` an die Runtime-Version des Laufs**
  (`runtime_handover.py`): `os.execv` ersetzt den Prozess durch
  `DATA/versions/ID/venv/bin/ki-dev` statt eines Plumbum-Aufrufs.
  Technische Begründung: Es entsteht kein Kindprozess, für den Frist
  und Exitcode festzulegen wären; Konsole, Signale und Exitstatus
  gehören danach dem Lauf in seiner Version, und die Befehlszeile nennt
  `/versions/ID/`. Entscheidung des Menschen vom 2026-11-30. Folge:
  Startfehler meldet `ki-dev` mit dem Systemfehler; danach meldet
  nur noch die Version des Laufs.
