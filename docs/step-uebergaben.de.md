# Übergaben und Vorlauf

[Zur Übersicht](step.de.md)

## Fehlende Felder und Fehlerfälle

| Exit | Bedeutung |
| --- | --- |
| 0 | Übergabe auf stdout (nach dem Vorlauf mit Prüfbericht) oder, am Ende des Ablaufs, die Nachricht der letzten Kante |
| 2 | Aufruf falsch (unbekannter Ablauf oder Zustand, Zustand ohne Übergabe, `ZUSTAND=DATEI` ungültig, doppelt oder für einen Zustand ohne Antwort, stdin mehrfach, `--preflight-args`/`--preflight-skip` ohne Vorlauf oder ungültig, Optionen der früheren Form), ungültige Antwort (Vertrag der Ops, Ereignis ohne Kante, Wächter verletzt), fehlende deklarierte Eingabe (mit Name und Herkunft), ungültige `feedback_max_chars` oder `base_max_chars`, zu lange Basisübergabe, Bead formal unvollständig, ungültige Vorlauf-Konfiguration; Sitzungsform: fehlendes `map`, anderer Anbieter als `codex` oder `claude`, ungültige Sitzungs-ID; stderr nennt z. B. die Feldpfade `metadata.handoff.source_refs` oder `metadata.handoff.source_refs[1]` |
| 1 | `bd` nicht lesbar (nicht gefunden — stderr nennt dann `Bead BEAD_ID nicht gefunden` —, Fehler, Zeitüberschreitung, unerwartete Antwort), fehlgeschlagener Vorlauf (Reparaturnachricht an den Umsetzer auf stdout), nicht lesbare Antwortdatei (Datei/stdin, kein UTF-8), nicht lesbare `pyproject.toml` (Basisgrenze). Sitzungsform: Sitzung fehlt, ist mehrdeutig oder besteht die Dialogprüfung nicht; Quellen-Datei abweichend; Quellen-Bead mehrdeutig oder nicht bestätigt; `bd`-Fehler. Kurze, bereinigte Ursache auf stderr |

Ist der Aufruf selbst falsch (Ablauf, Zustand, Antwortangaben, Optionen),
wird `bd` nicht gestartet. Beheben: fehlende Felder im Bead ergänzen
(`bd update …`) bzw. die genannte Antwort mitgeben und erneut aufrufen.

## Ablauf in wenigen Minuten

1. `ki-dev -f map step KARTE map`: Übergabe ausgeben, in einer neuen
   Agentensitzung einfügen. Danach mit `map.review` die Karte in einer
   frischen Sitzung prüfen lassen.
2. `ki-dev -f graph step KARTE graph`: der Agent legt dünne Vorgänge an;
   jeden mit `ki-dev -f graph step VORGANG graph.review` prüfen lassen.
3. `ki-dev -f materialize step VORGANG materialize`: je dünnem Vorgang eine
   Sitzung; danach `materialize.review`.
4. `ki-dev -f implement step VORGANG implement`: Übergabe in eine
   Umsetzungssitzung.
5. `ki-dev -f implement step VORGANG implement implement=done.json`:
   die Umsetzung ist erledigt, der
   [deterministische Vorlauf](#deterministischer-vorlauf-vor-der-review-übergabe)
   läuft; erst bei dessen Erfolg entsteht die Übergabe für eine **frische,
   getrennte** Review-Sitzung. Der Review-Text verlangt ein eigenes Urteil
   anhand von `description`, `design`, `acceptance_criteria`, Diff und
   Prüfbericht. Die Antwort gibst du mit `implement.review=antwort.json`
   weiter; das Schließen des Beads entscheidest du.

Der Block „Hinweis für den Menschen“ am Ende jeder Übergabe nennt die
Folgeschritte des aktuellen Zustands aus dem
[Ablauf](#zustände-und-befundklassen); du trägst sie weiter.

## Zustände und Befundklassen

Jeder Ablauf ist eine Phase mit eigenen Zuständen aus dem Muster
[`flow/patterns/review.toml`](../src/ki_dev/flow/patterns/review.toml);
der Katalog liefert auch Vokabular, Befundklassen und die Zustände
`source` und `finished`. Abläufe sind Daten, kein Code. Das gemeinsame
Ablaufformat
(`src/ki_dev/flow/model.py`) prüft ihn per JSON Schema und mit benannten
Regeln: Jedes Ziel existiert, jedes Review kennt die Pflichtereignisse seiner
Art (`[required]` im Katalog), und von jedem Zustand führt ein Weg zu
einen Endzustand. PASS führt in `map`, `graph` und `materialize` nach
`finished`; der Hinweis nennt den nächsten Ablauf. `implement` bindet
zusätzlich `ki_dev:finalize`: PASS führt nach `implement.freeze`.
`step` hält dort mit dem Hinweis `ki-dev -f implement resume RUN`.
Erst nach den vier Finalisierungsschritten erreicht der Ablauf
`finished`; technische Fehler führen wie im Muster nach `error`.

| Zustand | Wer | Bedeutung |
| --- | --- | --- |
| `P` (`map`, `graph`, `materialize`, `implement`) | Schreibagent | erstellt oder **ergänzt** das Ergebnis |
| `P.review` | getrennter Review-Agent | Urteil mit Befundklassen |
| `P.correction` | Schreibagent, bisherige Sitzung | behebt Befunde der Klasse `fix` |
| `P.decision` | Mensch | `accept`, `correct` oder `source` |
| `source` | Mensch, Planungssitzung | offene Frage braucht eine neue Quelle |
| `finished` | Mensch | Schließen entscheidest du |

Review-Befunde tragen eine Klasse. Das Urteil folgt der stärksten Klasse
(`decision` > `source` > `fix`), ohne Befund `PASS`:

| Klasse | Urteil | Weiter mit |
| --- | --- | --- |
| `fix` | `CHANGES` | `P.correction`, danach `P.correction=done.json` |
| `source` | `NEEDS_DECISION` | Planungssitzung, Import, **bestehende** Karte ergänzen |
| `decision` | `NEEDS_DECISION` | `P.decision` |

Beispiel: Ein Graph-Review findet eine offene Frage.

```text
graph.review --source--> source          Planungssitzung mit dem Menschen
source --imported--> finished            ki-dev step map --agent claude --session S2 --title T
map (neuer Lauf)                         Agent ergänzt die bestehende Karte K
map --done--> map.review                 ki-dev -f map step K map.review
map.review --PASS--> finished            ki-dev -f graph step K graph
graph (neuer Lauf)                       Agent ergänzt die bestehenden Vorgänge
```

Eine Entscheidung ohne erneutes Review (`accept`) hält der Mensch im Bead
fest, etwa als `metadata.source_map.review = "ACCEPTED_BY_DECISION"` samt
Begründung; sie ist kein PASS. Beads dürfen ihren Zustand als
`metadata.step.zustand` (ID aus der Tabelle) tragen; `ki-dev` liest ihn in
dieser Etappe noch nicht.

## Sitzung als Quelle (`step map`)

```bash
ki-dev step map --agent codex --session SESSION_ID --title 'Docker-Schicht'
ki-dev step map --agent claude --session SESSION_ID --title 'bd-Hook'
```

Erschließt eine lokale Codex- oder Claude-Sitzung als Quelle für den Schritt
`map`. Beide Anbieter liefern denselben geprüften Transkripttyp. Das
Positionswort `map` ist Teil des Aufrufs und das einzige erlaubte
Positionsargument. `--agent`, `--session` und `--title` sind erforderlich; `--agent` bezeichnet den
Anbieter der **Quellsitzung** (`codex` oder `claude`), nicht den späteren
Kartierungsagenten. Es gibt kein Dateipfadargument und keine automatische Wahl
der letzten Sitzung. Die Form lässt sich nicht mit einer `BEAD_ID`, einem
anderen Positionsargument mischen; auch `--agent`/`--session`
ohne `map` wird abgelehnt (Exit 2, vor jeder Schreibwirkung).
`--title` ist nichtleerer Text bis 120 Zeichen und muss Buchstaben oder
Ziffern enthalten; daraus entsteht der Dateislug. Der Titel wird nie aus
Gesprächsinhalten abgeleitet; fehlt er, endet der Aufruf mit Exit 2.

**Sitzungsordner:** Codex: `KI_DEV_CODEX_SESSIONS_DIR` (ausdrücklicher
Ordner), sonst `CODEX_HOME/sessions`, sonst der Projektwert unter
`tool.ki-dev.session.codex_sessions_dir`, sonst `~/.codex/sessions`. Die
Projektkonfiguration für beide Anbieter steht unter
[`session`: Zeitraum und Quellen](session.de.md#zeitraum-und-quellen). Claude:
`KI_DEV_CLAUDE_SESSIONS_DIR` (ausdrückliche Projektwurzel), sonst
`tool.ki-dev.session.claude_sessions_dir`, sonst `~/.claude/projects`;
gesucht wird `PROJEKT/SESSION_ID.jsonl`. Ein gesetzter, aber leerer
Wert ist ein Fehler (mit Klartextmeldung, ohne Traceback), ebenso ein nicht
lesbarer Ordner oder eine nicht lesbare Sitzungsdatei. Die ID darf nur aus Buchstaben, Ziffern, `_` und `-`
bestehen und muss genau eine Sitzung treffen.

**Dialogprüfung:** Die frühere strenge Annahme eines sauberen Wechsels mit
gleicher Anzahl (cg1) ist abgelöst. Wiederholte Rollen, Nachträge und eine
offene letzte Eingabe sind gültig und bleiben vollständig erhalten; bei Codex
zählen T1 (nur eine Rolle), T2 (ungleiche Anzahl) und T4 (Rollenbrüche) nur
als Diagnose, bei Claude zusätzlich offene Eingaben. Codex verlangt ein
eindeutiges, endliches `ordinal` und bei sauberem Wechsel passende
`turn_id`-Paare. Claude übernimmt menschliche Eingaben und `end_turn`-Text.
Assistant-Text mit `stop_reason=tool_use` oder explizitem `stop_reason=null`
(laufende/unterbrochene Antwort) zählt als Zwischenstand und wird ausgelassen;
ohne `end_turn` bleibt die Eingabe offen.
Technische Aufgabenmeldungen werden nur bei belegter Herkunft (`origin.kind`,
`turnOrigin`, `promptSource`) ausgelassen und gezählt, Slash-Befehlszeilen
nur ohne jede Herkunftsangabe, ebenso Verdichtungszusammenfassungen nur mit
beiden Kennzeichen (`isCompactSummary`, `isVisibleInTranscriptOnly`) und ohne
Herkunftsangabe; menschliche Zitate bleiben, auch mit führendem Tag. Jede `sessionId` muss der angeforderten Sitzung entsprechen. Ungültiges JSON (auch eine abgeschnittene letzte Zeile), unbekannte
Phasen oder Herkunft, ungültige Zeitstempel, leere Texte oder ein Transkript
ohne Beiträge brechen mit Exit 1 ab; es entsteht weder Datei noch Bead. Die Meldung nennt nur
Prüfcode, Zeile und Feldpfad (höchstens 10 Fälle je Prüfung), nie
Gesprächsinhalt. Sie weist auf eine Plausibilitäts-/Formatabweichung hin, nicht
auf einen bewiesenen CLI-Versionswechsel. Es gibt kein `--force`. Für neue
Formate bleibt ein getrenntes, nicht veröffentlichtes Entwicklungswerkzeug;
seine Ausgabe gehört nicht ungefiltert in einen Agentenkontext.

**Schreibwirkungen (lokal):**

1. Das normalisierte Transkript wird als datierter
   [Snapshot](session.de.md#datierte-jsonl-snapshots) unter
   `.local/var/transcripts/YYMMDDTHH_titel_sid8.jsonl` abgelegt (derselbe
   Speicher wie `ki-dev session transcript`). Ein identischer Stand wird
   wiederverwendet, auch unter anderem Titel; abweichender Inhalt am selben
   Schlüssel ist ein Fehler. Eine Sitzung ohne belegten Beginn
   (`started_at`) endet mit Exit 1 vor jedem Bead.
2. Ein Quellen-Bead wird über `bd list` gesucht (Schlüssel
   `metadata.handoff.source_key` aus Anbieter, Sitzung, Byte-Hash und
   Parserversion) und sonst per `bd create` angelegt. `metadata.handoff.source_refs`
   verweist auf den Snapshot; die Beschreibung nennt Quelle und Stand, aber
   keinen Gesprächsinhalt. Mehrere Treffer brechen ab. Ein früher angelegter
   Quellen-Bead, der noch auf die alte Ablage
   `.local/handoff/AGENT/SESSION_ID/DIGEST-PARSERVERSION.jsonl` verweist,
   bleibt gültig, solange diese Datei vorhanden ist; sie wird weder
   verschoben noch umgeschrieben.
3. Erst danach gibt der Befehl die bestehende `map`-Übergabe mit
   Quellenreferenz und Hinweis zum abschnittsweisen Lesen aus. Das Transkript
   erscheint weder auf stdout noch in Beads.

Geänderte Sitzungsbytes ergeben einen neuen Stand und einen neuen Bead; frühere
Quellen und Karten bleiben unberührt. Schlägt `bd` fehl (Exit 1), darf das
gültige Artefakt bleiben; der Wiederholungsaufruf verwendet es erneut. Nutze den
Aufruf seriell: Parallelimporte sind nicht abgesichert.

**Manuelle Fortsetzung:** Übergabe kopieren und in einer frischen
Kartierungssitzung einfügen, danach getrennt prüfen lassen. Die Karte geht mit
Wiederholungen, Präzisierungen und Widersprüchen inhaltlich um; der Parser
bereinigt nichts. Der Befehl startet keinen Agenten und legt keine Karte an,
beansprucht oder schließt nichts.

## Deterministischer Vorlauf vor der Review-Übergabe

Build darf gezielt entwickeln und testen; das ist kein pauschales Test-,
Typprüfer- oder Werkzeugverbot. Ein deterministischer Vorlauf entlastet die
Bau-Sitzung nur von mechanischem Linting/Formatieren und den abschließenden
Prüfungen. Die Review-Sitzung selbst startet keine Formatter, Linter,
Typprüfer oder Tests und keine Folgemodelle; sie liest Dateien, Diff,
Anforderungen und den Prüfbericht und beurteilt anhand dessen auch Testqualität und Abdeckung.

Erreicht ein Aufruf in `implement` den Zustand `implement.preflight`
(nach `implement=…` oder `implement.correction=…`), führt step diesen
Vorlauf selbst aus, **bevor** die nächste Übergabe entsteht — das erweitert
den sonst rein lesenden Vertrag ausdrücklich für diesen Aufruf. Ablauf: konfigurierte
Korrekturen seriell (Abbruch bei der ersten fehlgeschlagenen; restliche
Korrekturen **und** alle Prüfungen gelten dann als ausgelassen und erscheinen
so im Bericht; bereits erfolgte Änderungen bleiben unverändert stehen, es gibt
keinen automatischen Rückbau), danach — nur wenn alle Korrekturen erfolgreich
waren — alle konfigurierten Prüfungen. Die Zuordnung der Ergebnisse zum
Arbeitsstand liegt beim Menschen; der Vorlauf erzeugt weder Fingerprints noch
Git-Snapshots und erkennt keine Änderungen zwischen Prüfungen. Er braucht
dafür auch kein Git-Repository.

**Konfiguration:** projektlokale `pyproject.toml` (Orte aller
ki-dev-Konfigurationen listet `ki-dev config`), Tabelle
`tool.ki-dev.handoff.preflight`, Listen `corrections` (darf leer sein) und
`checks` (mindestens ein Eintrag), je Eintrag `name` (eindeutig über beide
Listen), nichtleere `argv`-Liste nichtleerer Zeichenketten ohne NUL/CR/LF,
positiver endlicher `timeout_s`. Die Länge von `argv` ist nicht begrenzt;
lange Befehle kürzt nur die Ausgabe (siehe **Ausgabe**).
Keine Autodetektion, keine automatische Installation, keine impliziten
Fixes; fehlt die Tabelle oder `checks`, enthält `argv` NUL/CR/LF, oder ist
die Datei kein gültiges UTF-8/TOML, ist das ein Konfigurationsfehler (Exit 2, vor jedem
Korrekturbefehl erkannt, unabhängig davon, welcher Eintrag betroffen ist). Prozessaufrufe laufen
ohne Shell im aktuellen Arbeitsverzeichnis (Projektwurzel) mit geerbter
Umgebung. Enthält das erste `argv`-Element einen Pfadtrenner, gilt es relativ
zur Projektwurzel (`scripts/pruefe.sh`); ein Name ohne Trenner wird im aktuellen
`PATH` gesucht, und zwar genau unter diesem Namen: `pruef_werkzeug` startet
nicht ersatzweise `pruef-werkzeug`, sondern meldet ohne exakten Treffer einen
Startfehler. Kein Commit, kein Zurücksetzen, kein Agentenstart, kein
Beads-Update.

**Ausgabe:** Während des Vorlaufs meldet stderr vor jedem gestarteten
Befehl eine Fortschrittszeile (`Vorlauf: tests läuft (Timeout 360 s) …`),
damit ein langer Lauf nicht wie ein Hänger aussieht; stdout bleibt davon
frei und lässt sich weiter umleiten (`> uebergabe.txt`).
Erfolg (Exit 0) — stdout enthält nur die Übergabe, angereichert
um einen kompakten Bericht (`PRUEFBERICHT vorlauf-start=…`, je Befehl
Status, gekürzter Ausgabe und `argv` mit eindeutigem Quoting mehrteiliger
Argumente). `name` und die Prozessausgabe werden von Steuerzeichen/ANSI-Codes
bereinigt und begrenzt. `argv` wird nicht maskiert; über 100 Zeichen wird sie
einzeilig mit sichtbarer Restlänge gekürzt (`pytest --desel…(+87)…test_y`).
Vollständig steht sie im Prüfartefakt, auf das genau eine Zeile verweist
(`Vollständig: .local/handoff/preflight/<Zeitstempel>.json`) — bei Erfolg in
der Übergabe, bei Exit 1 im Reparaturbefund. Eine abschließende Hinweiszeile nennt, dass PASS nur bei
unverändertem Arbeitsbaum und Bead gilt und ki-dev das beim Eingang der Antwort
prüft.
Prüf- oder Ausführungsfehler (Exit 1) — stdout trägt die Reparaturnachricht; ihr Befund listet
jeden konfigurierten Befehl mit seinem tatsächlichen Status (auch bereits
erfolgreiche Korrekturen und wegen eines vorherigen Fehlschlags ausgelassene
Befehle), statt nur die fehlgeschlagenen zu zeigen; volle Prozesslogs
bleiben außen vor. Der Befund endet mit dem Ort der Konfiguration
(`Konfiguration: pyproject.toml [tool.ki-dev.handoff.preflight]`) und, wenn
eine Prüfung (nicht eine Korrektur) gescheitert ist, dem einmaligen Ausweg
(`Einmalig ergänzen: --preflight-args tests=ARGS`). Ein Prüfartefaktfehler außerhalb eines
einzelnen konfigurierten Befehls (z. B. Artefaktverzeichnis nicht schreibbar)
erscheint als eigener kurzer `Vorlauf-Ausführungsfehler` statt eines
unbehandelten Programmabbruchs; bereits gelaufene Befehle (bestanden wie
fehlgeschlagen, jeweils nicht zurückgesetzt) werden dabei mit aufgeführt,
nicht verworfen. Details stehen bei Bedarf als lokales
Prüfartefakt unter `.local/handoff/preflight/` (nicht versioniert, kein
Projektmemory).
Ungültige Konfiguration oder ein formal unvollständiger Bead (Exit 2) werden
vor dem ersten Korrekturbefehl erkannt.

Der Vorlauf gehört zum manuellen `handoff`-Ablauf. Gemeinsame Helfer dürfen
klein umstrukturiert und wiederverwendet werden, wenn Ein-/Ausgabeverträge und
Betriebsverhalten anderer Features erhalten bleiben und dies tatsächlich
Arbeit spart. Die vorhandenen Git-Helfer lesen Commit-Referenzen oder verlangen
einen sauberen Arbeitsbaum; sie ersetzen keinen Vergleich uncommitteter
Inhalte. Für diesen optionalen Schutz wird keine neue Infrastruktur gebaut.
