[← README](../README.md#ki-dev-an-sich-selbst) · [English](verwalter.en.md)

# Verwalter

ki-dev führt **einen Lauf für einen Vorgang** aus. Welcher Vorgang als
Nächstes dran ist, ob er klein genug ist und wie ein Halt entschieden
wird, liegt eine Schicht darüber: beim Verwalter.

| Wer verwaltet | Wo |
|---|---|
| ein Mensch | in den Beispielen der README und in jedem neuen Repo |
| eine Agenten-Sitzung (Claude Opus) | im Umbau von ki-dev seit dem 12.11.2026 |
| Code (◇ geplant) | Bead-Graph-Durchgang und Ablaufkette ([Architektur](vertiefung.de.md#architektur)) |

ki-dev kennt die Rolle nicht. Der Verwalter benutzt dieselbe
Befehlszeile wie ein Mensch.

## Eine Runde des Verwalter-Agenten

```text
bd ready                         nächster bereiter Vorgang im Graph
bd show ID                       Vorgang lesen; zu groß: tiefer schneiden
Kontingent lesen                 reicht es nicht: bis zum Fensterende warten
Profil schreiben                 Modell je Rolle, Tests, Grenzen nach Größe
ki-dev -f implement start ID     der Lauf schreibt, testet und prüft
ki-dev -f implement resume LAUF  einen Halt beantworten (--answer)
Protokollzeile schreiben         dann der nächste Vorgang
```

## Regeln des Menschen

Die Sitzung beginnt mit einer Startdatei. Ihre Regeln, sinngemäß:

- **Code schreiben die Läufe.** Der Verwalter schreibt Vorgänge,
  Profile, Prüfbefehle und seinen Stand. Ausnahme: ein kleiner Fehler
  in ki-dev, der den Lauf blockiert; dann direkt beheben, mit Test, und
  im Protokoll nennen.
- **Verbessern statt umgehen.** Fehlt ki-dev etwas, entsteht ein
  Vorgang, und ein Lauf setzt ihn um.
- **Ein Lauf zur selben Zeit;** keine Agenten außerhalb von ki-dev.
- **Zweimal gescheitert:** kein dritter Lauf. Der Vorgang wird tiefer
  geschnitten.
- **Stand in Dateien, nicht im Gespräch:** eine Standdatei mit höchstens
  5 000 Zeichen und eine Protokollzeile je Lauf (Modell, Dauer, Aufrufe,
  Kontingent vorher und nachher, Ergebnis, Eingriffe).
- **Kontextgrenze:** Über 20 % Kontext startet die Sitzung keine neuen
  Läufe und schreibt die Übergabe für die nächste Sitzung.
- **Nicht erlaubt:** `git push`, Änderungen an `main`, Tests oder Doku
  löschen, Regeln des Projekts ändern.

Die Grenzen je Lauf stehen in den Regeln, nach Größe des Vorgangs:

| Größe | Umsetzer | je Aufruf | je Lauf |
|---|---|---|---|
| klein | Claude Sonnet, Effort `medium` | 1,5 USD, 40 Turns | 5 USD |
| mittel | Claude Opus, Effort `high` | 5 USD, 80 Turns | 15 USD |

Kostet ein Aufruf deutlich mehr, ist das ein Befund zum Schnitt des
Vorgangs; die Grenze wird nicht angehoben.

## Was beim Menschen bleibt

Ziele, Regeln und Abnahme; die Auswahl der Leitlinien je Rolle; der
Wortlaut der Problemsätze in der README; das Hochladen.

## Grenzen

- **Regeln in Prosa:** Der Verwalter-Agent folgt einem Text und kann
  ihn verfehlen. Deshalb sind Bead-Graph-Durchgang und Ablaufkette als
  Code geplant.
- **Nicht im Repo:** Startdatei, Standdatei und Protokoll liegen beim
  Autor. Nachprüfbar sind hier die Commits der Läufe
  ([ki-dev an sich selbst](../README.md#ki-dev-an-sich-selbst)).
- **Sitzungswechsel:** Eine Sitzung endet an ihrer Kontextgrenze. Die
  nächste startet heute der Mensch; ein Ablauf dafür ist in Arbeit.
