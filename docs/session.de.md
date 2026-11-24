# Sitzungen als Snapshot (`ki-dev session`)

`ki-dev session` archiviert lokale Codex- und Claude-Sitzungen als datierte
JSONL-Snapshots. Mit einem Zeitraum werden alle passenden Sitzungen aus den
konfigurierten Rohsitzungsordnern ergänzt:

```bash
ki-dev session transcript --since 2026-10-01 --until 2026-10-28
```

stdout enthält je Sitzung den Snapshot-Pfad; stderr zeigt die Bilanz.
Identische Stände werden wiederverwendet, neue Stände zusätzlich abgelegt.
Der Zielordner ist `.local/var/transcripts/`. Der Aufruf braucht keinen Titel.

`session list` zeigt die neuesten Sitzungen beider Anbieter nummeriert. Die
Nummer wählt eine Sitzung für `show` und `export`. Automatische Bau- und
Review-Aufträge sowie bekannte Testsitzungen werden standardmäßig
ausgeblendet. Die Suche nach Inhalten und Listen zuletzt angesehener Sitzungen
sind noch nicht enthalten. Eine Sitzung lässt sich auch gezielt per ID ablegen:

```bash
ki-dev session transcript 0de11ef0-1ad2-48ad-af5c-45fa89e5ecab --agent claude --title 'Zustandstabelle'
# .local/var/transcripts/261005T22_zustandstabelle_0de11ef0.jsonl
```

## Zeitraum und Quellen

`--since` schließt die untere Grenze ein. Ein Datum (`YYYY-MM-DD`) beginnt um
00:00 UTC. `--until` mit Datum schließt den ganzen UTC-Tag ein; ein genauer
ISO-Zeitpunkt mit Zeitzone ist dagegen eine ausgeschlossene obere Grenze.
Beispiel: `--since 2026-10-28T10:00:00+02:00 --until 2026-10-28T12:00:00Z`.
Ein Zeitpunkt ohne Zeitzone und ein umgekehrter Zeitraum sind Aufruffehler.

Ausgewählt wird nach **letzter protokollierter Aktivität** (`last_activity_at`),
nicht nach Sitzungsbeginn oder Dateiänderungszeit. Eine früher begonnene,
im Zeitraum zuletzt aktive Sitzung wird vollständig archiviert. Fehlt eine
belegte Aktivitätszeit, wird sie bei einer Zeitraumwahl als Fehler gemeldet.
`--all` archiviert ohne Zeitgrenze. Der Sammelexport hat kein Listenlimit;
`--agent codex` beziehungsweise `--agent claude` begrenzt den Anbieter.

Vor der Dialogprüfung werden die Zeitstempel der Rohzeilen eingegrenzt.
Liegt dieser gesamte Bereich außerhalb des Zeitraums, zählt die Sitzung als
„außerhalb“, auch wenn ihr Dialog leer oder unbrauchbar ist. Steuerereignisse
können den Bereich erweitern; bei einer möglichen Überschneidung entscheidet
weiterhin die normalisierte letzte Aktivität. Sind Rohzeiten nicht bestimmbar
oder Zeilen beschädigt, bleibt die volle Prüfung mit sichtbaren Fehlern nötig.
Die Dateiänderungszeit dient nicht zum Ausschluss, da Kopien oder
wiederhergestellte Dateien abweichende Zeiten haben können.

Der Sammelexport lädt die Projektkonfiguration einmal und verwendet die
gefundenen Dateipfade direkt. Historische Rohdateien werden für die
Zeitprüfung weiterhin gelesen; eine Dialogvalidierung und das Hashen sind
nur für mögliche Treffer nötig.

Die Projektdatei `pyproject.toml` kann Quellen und zusätzliche auszublendende
Arbeitsverzeichnisse festlegen. Relative Pfade beziehen sich auf das aktuelle
Projektverzeichnis; `~` wird aufgelöst. `ki-dev config` nennt diesen Abschnitt:

```toml
[tool.ki-dev.session]
codex_sessions_dir = "/pfad/zu/codex/sessions"
claude_sessions_dir = "/pfad/zu/claude/projects"
exclude_cwd = ["/pfad/testlaeufe/*"]
```

Explizite Umgebungsvariablen haben Vorrang: Codex liest zuerst
`KI_DEV_CODEX_SESSIONS_DIR`, dann `CODEX_HOME/sessions`, dann den Projektwert,
sonst `~/.codex/sessions`. Claude liest `KI_DEV_CLAUDE_SESSIONS_DIR`, dann den
Projektwert, sonst `~/.claude/projects`. Ungültige Konfiguration wird gemeldet.
Diese Quellen gelten auch für direkte ID-Aufrufe.

Ein Sammelexport setzt nach einzelnen Lese- oder Speicherfehlern fort. Er
meldet Anbieter, Sitzungs-ID und Diagnose auf stderr und endet bei mindestens
einem solchen Fehler mit Exit 1. Erfolgreiche Snapshots bleiben erhalten.

Sitzungen ohne jeden Dialog sind dabei kein Fehler: Meldet der Adapter
ausschließlich, dass keine Nachricht vorhanden ist (Codex: `T0` als einziger
Prüfcode bei einem `session_meta` mit passender `payload.id`; Claude: keine
Transkriptbeiträge), überspringt der Sammelexport (`--all` und Zeitraum) die
Sitzung ohne stderr-Zeile und ohne Snapshot. Die Schlusszeile nennt ihre Zahl
(„N ohne Dialog“); der Exitcode bleibt davon unberührt. `T0` zusammen mit
einem weiteren Prüfcode und `T0` in einer Codex-Datei ohne passendes
`session_meta` sind Fehler.
Einzelaufrufe (`session transcript ID`, `show`, `export`) melden eine leere
Sitzung weiterhin als Fehler mit Exit 1.

## Automatische Sitzungen ausblenden

Liste, Nummernauswahl und Sammelexport verwenden denselben Filter **vor** dem
Listenlimit. Von ki-dev oder anderen Werkzeugen erzeugte Sitzungen sind
ausgeblendet. Merkmal ist der nicht-interaktive Start ohne menschliche
Eingabe, nicht der Wortlaut des Prompts:

- **Codex:** Sitzungen aus `codex exec` (`session_meta.payload.source` ist
  `exec`) sind automatisch.
- **Claude:** Eine Sitzung aus `claude --print` ist automatisch, wenn ihre
  erste Eingabe SDK-Herkunft trägt (`promptSource` und `turnOrigin` gleich
  `sdk`, kein `origin`) und die Datei danach keine menschliche Eingabe
  enthält. Menschlich ist eine user-Zeile mit `origin.kind=human` und eine
  Eingabe aus der Warteschlange (`queued_command`) mit derselben Herkunft.
  Nur bei SDK-Start liest der Filter die ganze Datei; sonst nur den Vorspann.

Daneben blendet der Filter Codex-Subagenten, die generierten Bau- und
Review-Aufträge älterer Läufe ohne Herkunftsmerkmal sowie Arbeitsverzeichnisse
unter `pytest-of-*`, `readme-check` und `readme-walkthrough` aus.
`exclude_cwd` ergänzt diese Verzeichnismuster (`*` und `?` als Platzhalter).

Ein beliebiges temporäres Arbeitsverzeichnis reicht nicht zum Ausblenden.
Unbekannte, beschädigte oder nicht lesbare Sitzungsdateien bleiben zur
sichtbaren Prüfung erhalten, auch wenn der Fehler erst nach einer SDK-Eingabe
auftritt.

`--include-tests` nimmt die ausgeblendeten Sitzungen wieder in die Auswahl
auf. Bei `show -n` und `export -n` muss dieselbe Option wie bei `list` gelten:

```bash
ki-dev session list 20 --include-tests
ki-dev session show -n 2 --include-tests
ki-dev session transcript --since 2026-10-01 --include-tests
ki-dev session transcript --all --include-tests
```

Ein direkter ID-Aufruf bleibt unabhängig vom Filter möglich. Der Filter
ändert oder löscht keine Rohsitzungen oder bereits gespeicherten Snapshots.

Dieselbe Regel hält die Startart im Snapshot fest: Jeder Snapshot aus einer
Rohquelle trägt im Kopf `automatic` (`true` für eine ausgeblendete,
`false` für eine sichtbare Sitzung). Das gilt für `session transcript` mit
`SESSION_ID` (je Teil) und mit `--all`/`--since`/`--until`, mit und ohne
`--include-tests`, sowie für `session export --format jsonl` mit
`SESSION_ID` oder `-n`. Sitzungen aus `claude --print` ohne menschliche
Eingabe ergeben weiterhin keinen Snapshot, weil der Claude-Parser ihre
SDK-Eingabe ablehnt. `session utterances` sondert die user-Nachrichten
automatischer Snapshots aus (siehe [Äußerungen des
Menschen](#äußerungen-des-menschen-session-utterances)).

## Datierte JSONL-Snapshots

**Name:** ohne Titel `YYMMDDTHH_agent_sid8.jsonl`, mit Titel weiterhin
`YYMMDDTHH_titel_sid8.jsonl`. Der Anbieter ersetzt nur das Dateinamensegment;
es wird kein Ersatztitel gespeichert.

**Teile:** Claude legt eine Sitzung unter ihrem Projektordner ab
(`~/.claude/projects/PROJEKT/SESSION_ID.jsonl`). Läuft dieselbe Sitzung in
einer zweiten Umgebung weiter, etwa erst im Container unter `/workspace` und
dann lokal, liegt dieselbe ID in zwei Projektordnern. Jede Quelle ist dann ein
eigener Teil mit eigenem Snapshot; nichts wird zusammengeführt. An den Stamm
kommt `-teilN`, zum Beispiel `YYMMDDTHH_claude_sid8-teil2.jsonl`. `N`
zählt ab 1 nach der frühesten Rohzeit der Quelle; Quellen ohne belastbare Zeit
kommen zuletzt, bei Gleichstand entscheidet der Ordnername. Die Nummer zählt
alle Quellen der ID im Sitzungsordner, auch automatische Sitzungen. Eine
Sitzung mit nur einer Quelle behält ihren Namen ohne Zusatz. Codex kennt keine
Teile: Dieselbe Codex-ID in zwei Tagesordnern bleibt mehrdeutig (Exit 1, kein
Snapshot).

| Teil | Herkunft | Beispiel |
|---|---|---|
| `YYMMDDTHH` | Sitzungsbeginn (`started_at`) in UTC; nur 2000–2099 | `261005T22` |
| `titel` | Slug aus `--title`: klein, `ä→ae`, `ß→ss`, sonst `-`; höchstens 40 Zeichen | `zustandstabelle` |
| `sid8` | erste 8 Zeichen der Sitzungs-ID | `0de11ef0` |
| `-teilN` | nur bei mehreren Projektordnern derselben Claude-ID; Nummer nach frühester Rohzeit | `-teil2` |

Der genaue Zeitpunkt steht im Kopf. Fehlt der belegte Sitzungsbeginn, endet
der Aufruf mit Exit 1. Ein Export- oder Dateidatum wird nicht als Ersatz
eingesetzt. `--title` ist optional. Ein angegebener Titel muss nichtleerer
Text mit höchstens 120 Zeichen sein und Buchstaben oder Ziffern enthalten.
Ohne Titel steht `"title": null` im Kopf. Der Titel wird nie aus dem
Prompttext abgeleitet.

**Inhalt:** Zeile 1 ist genau ein Kopf, danach folgt eine Nachricht je Zeile.

```json
{"type": "transcript_meta", "version": 1, "agent": "claude", "session_id": "0de11ef0-…", "started_at": "2026-10-05T22:24:18.979Z", "last_activity_at": "…", "title": "Zustandstabelle", "project": "-workspace", "automatic": false, "source_digest": "…64 hex…", "parser_version": "claude-dialog-2", "diagnostics": {}}
{"type": "message", "position": 1, "ordinal": null, "role": "user", "text": "…", "source_line": 3, "timestamp": "…"}
```

`project` nennt den Projektordner der Claude-Quelle (zum Beispiel
`-workspace`), bei Codex steht `null`. Neue Snapshots schreiben das Feld
immer; im Schema ist es optional, damit ältere Snapshots ohne das Feld lesbar
bleiben. `session export --snapshot DATEI --format jsonl` behält es.

`automatic` hält die Startart der Rohquelle fest (siehe [Automatische
Sitzungen ausblenden](#automatische-sitzungen-ausblenden)): `true` oder
`false`. Neue Snapshots schreiben das Feld immer direkt nach `project`.
Ältere Snapshots ohne das Feld und das Altformat gelten als unbekannt
(`null` im Speicher) und werden wie bisher behandelt.
`session export --snapshot DATEI --format jsonl` behält den gespeicherten
Wert. Ein anderer Typ als Wahrheitswert oder `null` verletzt den Vertrag;
die Meldung nennt Datei und Feld, nie den Wert.

Das Schema (`session_snapshot.py`, Draft 2020-12) prüft „erst der Kopf, dann
nur Nachrichten“ mit `prefixItems`/`items`. Die Feldregeln der Nachrichten
stammen aus dem gemeinsamen Transkriptvertrag (`session_transcript.py`). Ein
Kopf an einer anderen Stelle ist ein Fehler.

**Identität und Wiederholung:** Die Identität eines Snapshots besteht aus
`agent`, `session_id`, `source_digest` und `parser_version`. Titel,
Projektordner (`project`), Startart (`automatic`) und Dateiname gehören nicht
dazu. Ein vorhandener Snapshot gleicher Identität wird deshalb auch ohne Feld
`project` oder `automatic` wiederverwendet und nie überschrieben, und byte-gleiche Quellen in zwei Projektordnern ergeben eine
Datei.

- Gleicher Stand: Die vorhandene Datei wird wiederverwendet, auch bei
  anderem Titel.
- Neuer Quellstand derselben Sitzung: Er erhält ein Suffix vor `.jsonl`, zum
  Beispiel `…_0de11ef0-3fa2b9c1.jsonl`. Ist das Suffix schon belegt, wird es
  deterministisch verlängert (8, 12, 16, 24, 32 oder 64 Zeichen des Digests).
- Gleiche Identität mit abweichendem Inhalt ist ein Fehler.
- Vorhandene Dateien werden nie überschrieben. Die Datei wird zuerst
  temporär geschrieben und dann per `os.link` veröffentlicht. Ein Fehler
  hinterlässt keine scheinbar fertige Datei.

**Ort:** Standard ist `.local/var/transcripts/` im Projekt. Der Ordner ist
nicht versioniert, weil Snapshots Gesprächsinhalte enthalten. `--dir ORDNER`
wählt einen anderen Ordner.

## Ältere Formate

Gelesen wird ausdrücklich nur ein bekanntes Altformat. Andere Formate werden
mit ihren Schlüsseln abgelehnt, ohne Werte auszugeben. Bestände werden nicht
umbenannt oder konvertiert.

| Format | Ort | Schlüssel je Zeile | Behandlung |
|---|---|---|---|
| `handoff-v0` | `.local/handoff/AGENT/SESSION_ID/DIGEST-PARSER.jsonl` | `position, ordinal, role, text, source_line, timestamp` | lesbar; Identität aus dem Pfad, Titel und Zeiten bleiben leer |
| Auszugsformat A | Quellen-Beads scy8 und pxhz (nicht veröffentlicht) | Index-Zeilen eines Sitzungsarchivs (`document_id`, `message_role`, …) | nur inventarisiert |
| Auszugsformat B | Quellen-Beads 4bck und 2m38 (nicht veröffentlicht) | `ordinal, role, text` | nur inventarisiert |
| Auszugsformat C | Quellen-Beads 0cnn, skkh, 78o3 und 7zrv (nicht veröffentlicht) | `role, text, timestamp` | nur inventarisiert |

## Aufrufe und Schreibwirkungen

| Aufruf | Wirkung |
|---|---|
| `session transcript ID --agent A [--title T] [--dir D]` | schreibt einen Snapshot und gibt seinen Pfad aus; bei Claude-Teilen je Teil einen, jeder Pfad eine Zeile |
| `session transcript --since DATUM [--until DATUM] [--agent A] [--dir D] [--include-tests]` | ergänzt alle passenden Sitzungen im Archiv |
| `session transcript --all [--agent A] [--dir D] [--include-tests]` | ergänzt alle Sitzungen nach Filter ohne Zeitgrenze |
| `session list [ANZAHL] [--agent A] [--include-tests]` | listet die neuesten Sitzungen nummeriert mit Vorschau und schreibt nichts; jeder Claude-Teil ist eine eigene Zeile mit Teilnummer und Projektordner, `-n NR` liest genau diese Quelle |
| `session show -n NR [--agent A] [--include-tests] [--pager]` | zeigt Eintrag NR der Liste an |
| `session export -n NR [--agent A] [--include-tests] --format …` | dasselbe als Export |
| `session show ID --agent A [--pager]` | zeigt die Rohsitzung an und schreibt nichts; bei mehreren Teilen Exit 1 mit der Zahl der Teile und Verweis auf `session transcript` und `--snapshot` (ebenso `export ID`) |
| `session show --snapshot DATEI [--pager]` | zeigt einen gespeicherten Snapshot an (auch `handoff-v0`) |
| `session export ID --agent A --format markdown\|jsonl [--title T] [--output DATEI]` | Ausgabe auf stdout oder in eine **neue** Datei; kein Archiv |
| `session export --snapshot DATEI --format …` | dasselbe aus einem Snapshot |
| `session utterances DIR --output DATEI --rejected DATEI` | schreibt Äußerungen und Ausgesondertes in zwei **neue** Dateien, siehe [Äußerungen des Menschen](#äußerungen-des-menschen-session-utterances) |

```bash
ki-dev session show 0de11ef0-1ad2-48ad-af5c-45fa89e5ecab --agent claude --pager
ki-dev session export --snapshot .local/var/transcripts/261005T22_zustandstabelle_0de11ef0.jsonl --format markdown > zustandstabelle.md
```

**Liste:** `list` führt ohne `--agent` alle Anbieter zusammen (Standard:
10 Einträge, `ANZAHL` ändert das). Je Eintrag stehen Nummer, Anbieter, letzte
Aktivität (lokale Zeit, aus dem Transkript; fehlt sie, `—`), die ganze
Sitzungs-ID und eine Vorschau: je der Anfang (60 Zeichen, einzeilig) des
ersten Mensch- und des ersten Agent-Beitrags. Die Reihenfolge folgt der
Änderungszeit der Sitzungsdatei, bei Gleichstand Anbieter und ID. Unterordner
(Subagenten) und Dateien ohne erkennbaren Sitzungsnamen zählen nicht. Eine
nicht lesbare Sitzung erscheint als Zeile `nicht verwendbar: …` mit Prüfcodes,
nie mit Inhalt. Zunächst werden nur die Dateireferenzen sortiert. Danach
werden die Vorspänne geprüft, bis die gewünschte Anzahl nach Filter erreicht
ist; ältere Sitzungen müssen dafür nicht geöffnet werden.

Die Ordner sind dieselben wie bei `show` und dem Sammelexport (siehe
[Zeitraum und Quellen](#zeitraum-und-quellen)). Fehlt ein Ordner, meldet `list` das als Hinweis auf
stderr; mit ausdrücklichem `--agent` ist es ein Fehler (Exit 1).

```bash
ki-dev session list 5
ki-dev session show -n 2 --pager
```

`-n NR` gilt für die Liste zum Zeitpunkt des Aufrufs, mit demselben `--agent`
und `--include-tests` wie bei `list`. Neue Sitzungen verschieben die Nummern; die ID in der Liste
bleibt stabil. `-n` lässt sich nicht mit `SESSION_ID` oder `--snapshot`
mischen (Exit 2); eine zu große Nummer ist Exit 1. Die Nummer ist an keinen
gespeicherten Listenstand gebunden. Für eine feste Auswahl über mehrere
Aufrufe die angezeigte Sitzungs-ID mit `--agent` verwenden.

**Anzeige:** `show` gibt Titel, Anbieter, Sitzung und Zeiten einmal aus
(fehlende Zeiten als `—`). Danach folgt je Beitrag eine Linie mit Position,
Rolle (`Mensch`/`Agent`) und Zeit, darunter der Text als Markdown. Die
Kopfzeile eines Snapshots erscheint nie als Beitrag. Ohne gespeicherten Titel
steht `AGENT-Sitzung ID` an seiner Stelle.

**Pager:** `--pager` verwendet den eingebauten Pager von Rich
(`Console.pager`, intern `pydoc.pager`). Er startet `$MANPAGER`, `$PAGER` oder
`less`. Für `less` ergänzt `ki-dev` für die Dauer der Anzeige `LESS=-R`, damit
Farben ankommen; ein vorhandenes `-R`/`-r` bleibt unverändert. Ist die Ausgabe
umgeleitet (`| head`, Datei), startet kein Pager: Die Ausgabe ist ungekürzt
und ohne Farbcodes. Schließt der Leser früh (`q` im Pager, `| head`), endet
der Aufruf ohne Fehlermeldung. Start- und Exitfehler des Pagers meldet die
Shell. Das ist eine dokumentierte Ausnahme zur
[Technikleitlinie](technikleitlinie.de.md#ausnahmen).

**Export:** `jsonl` folgt dem Snapshot-Vertrag. Der Titel kommt aus
`--title` oder aus dem gespeicherten Snapshot; fehlen beide, bleibt er im
JSONL-Kopf `null`. `markdown` enthält denselben Transkriptinhalt (`# Titel`, dann
`## Position Rolle · Zeit` je Beitrag). stdout enthält nur die Daten,
Diagnosen gehen nach stderr. `--output` legt nur eine neue Datei an; eine
vorhandene Datei bleibt unverändert (Exit 1).

Exitcodes: `0` Erfolg; `1` Sitzung oder Snapshot nicht verwendbar (die
Meldung nennt nur Prüfcode, Zeile und Feldpfad); `2` falscher Aufruf
(Anbieter, ID, Titel, Format oder gemischte Auswahl), vor jedem
Dateizugriff.

## Äußerungen des Menschen (`session utterances`)

`session utterances` liest alle Snapshots `*.jsonl` eines Ordners und gibt die
user-Nachrichten des Menschen als JSONL aus, je Zeile mit Fundstelle:

```bash
ki-dev session utterances .local/var/transcripts \
  --output aeusserungen.jsonl --rejected ausgesondert.jsonl
```

Eine Zeile in `--output` enthält `id`, `session` (erste 8 Zeichen der
Sitzungs-ID), `time` (Zeitstempel der Nachricht oder `null`), `file`,
`position`, `source` (`transcript`), `text` und `also_in`. Die `id` lautet
`YYMMDDTHH_KENNUNG#POSITION`: Zeitteil des Dateinamens, dann die
Sitzungskennung ab den 8 Zeichen der ID mit den Zusätzen des Dateinamens.
Ein neuer Stand derselben Sitzung (`-` und Digest) und ein Teil (`-teilN`)
behalten so eigene Kennungen; derselbe Stand unter mehreren Titeln ergibt
dieselbe. Ein Dateiname außerhalb dieses Schemas ist ein Fehler.

Ausgesondert werden, je Zeile mit `id`, `reason` und `text`:

- **`automatic`:** alle user-Nachrichten eines Snapshots mit
  `"automatic": true`, vor allen anderen Klassen. Nur die Überholung
  (`superseded`) wird vorher über alle Snapshots bestimmt: Ein älterer
  Stand ohne das Feld wird auch von einem neueren automatischen überholt.
  Snapshots mit `false` oder ohne das Feld werden wie bisher geprüft.
- **`flow`:** ki-dev-Übergaben. Maßgeblich ist der Anfang der Nachricht
  nach Leerraum. Die Anfänge stammen aus der ersten Zeile jeder
  mitgelieferten Vorlage, die mit `Schritt:` oder `Empfänger:` beginnt, bis
  zum ersten Platzhalter oder einer Klammerangabe, etwa `Schritt: implement`
  oder `Empfänger: Umsetzer`. Hinzu kommen die generierten Bau- und
  Review-Aufträge älterer Läufe, die auch der Sitzungsfilter erkennt.
- **`pasted`:** eingefügte Absätze. Das sind Code-Zäune, Absätze, deren
  Zeilen alle mit `>`, `│`, `⏺` oder `$` beginnen, und ganze Zitate in „…“
  über 80 Zeichen. Im Text steht an ihrer Stelle `[…]`. Hüllen
  `<pasted_content …>` sind kein Fremdmerkmal: Nur die Hülle entfällt, der
  Inhalt wird wie eigener Text geprüft.

Gleicher Text nach Leerraum-Normalisierung zählt einmal. Es bleibt die
früheste Nachricht nach Zeitstempel, Nachrichten ohne Zeitstempel zuletzt,
bei Gleichstand nach `id`. Die übrigen Kennungen stehen in `also_in`. Das gilt
auch für kurze Texte wie „ja“. Zwei verschiedene Texte unter derselben `id`
sind ein Fehler.

Weitere Klassen:

- **`empty`:** Bleibt nach Hülle und eingefügten Absätzen nur Leerraum und
  Platzhalter `[…]`, entsteht keine Äußerung; die Nachricht zählt als `empty`.
- **`superseded`:** Kollidiert eine `id` mit abweichendem Text und tragen die
  zwei Snapshots `parser_version` derselben Art mit verschiedener Endnummer
  (`claude-dialog-1`/`-2`), gilt die ganze Datei mit der höheren Nummer. Die
  Nachrichten der anderen Datei zählen als `superseded` und gehen nicht in
  die Äußerungen. Bei anderer Art oder gleicher Nummer bleibt es ein Fehler.
- **`unreadable`:** Verletzt das Transkript eines Snapshots den Vertrag
  (etwa nicht fortlaufende Positionen oder ein ungültiges Datum), steht die
  Datei in `--rejected` (`id` = Dateiname, `text` = Meldung ohne Inhalt) und
  der Lauf geht weiter.

stderr enthält zum Schluss eine Zeile mit Zahl und Zeichen je Klasse:
`utterances`, `automatic`, `flow`, `pasted`, `duplicate`, `wrapper`
(entfernte Hüllen), `empty`, `superseded` und die Rohsumme `raw` aller
user-Nachrichten. Ohne die Platzhalter `[…]` ergeben die Klassen zusammen die Rohsumme. `unreadable`
folgt danach als Zahl der Dateien und liegt außerhalb der Rohsumme.

Beide Ausgabedateien müssen neu sein und werden nie überschrieben. Scheitert
das Schreiben einer Datei, entfernt der Aufruf die von ihm angelegten
(Exit 1: „Ausgabe nicht schreibbar“). Ein nicht lesbarer Ordner ist Exit 1
mit Pfad und Fehlerart. Eine Snapshot-Zeile ohne gültiges JSON oder ohne
Pflichtfeld wie `text` beendet den Aufruf mit Exit 1. Die Meldung nennt Datei
und Zeile, nie Inhalte, und es entsteht keine Ausgabedatei.
