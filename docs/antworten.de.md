# Pflichtfelder, Antworten und Laufbasis

[Zum Paketformat](ablaufpakete.de.md) ·
[Ausführer](ausfuehrer.de.md)

Diese Seite beschreibt, was eine Übergabe eines Laufs
(`ki-dev -f ABLAUF start`/`resume`) vom Bead verlangt, welche Antworten
das Review-Muster erwartet und welche Grenze ein Lauf als Laufbasis
festhält.

## Pflichtfelder je Zustand

Welche Bead-Felder eine Übergabe braucht, steht im Ablauf am Zustand
(`[phase.require]`, z. B. `review = ["source_refs"]`); die Prüfung in
`ops/context` kennt keine Phase. Die Tabellen unten zeigen die Werte
der mitgelieferten Abläufe.

### Geerbte Epic-Hinweise

Ein Epic-Hinweis vermittelt Ziel, Zusammenhang und begründende Entscheidungen
des Elternvorhabens. Er hilft dem Agenten, die Aufgabe eines untergeordneten
Vorgangs im Ganzen zu verstehen und eine dazu passende Lösung zu entwickeln.
Die Übergabe fordert dazu auf, diesen Kontext zu berücksichtigen und
Widersprüche zum konkreten Auftrag zu melden.

Beispiel für den Kontext eines Epics:

> Wir erproben manuelle Agentenübergaben, bevor wir den Ablauf automatisieren.
> Der Mensch startet die Sitzungen und entscheidet über weitere Schritte.

Ein Kind-Vorgang zur Vorbereitung einer Übergabe kann daraus verstehen,
warum ein automatischer Agentenstart am Ziel des Epics vorbeigehen würde.
Der Hinweis darf auch geltende Einschränkungen enthalten; sein Zweck reicht
über eine Sammlung von Handlungsregeln hinaus.

Untergeordnete Vorgänge erben automatisch `metadata.handoff.epic_context`
aus ihren Epic-Vorfahren über Beads-Beziehungen vom Typ `parent-child`.
Auch Zwischenvorgänge ohne eigenen Hinweis unterbrechen die Vererbung nicht.
Die Übergabe nennt die Epic-ID und zeigt Hinweise vom äußersten zum nächsten
Epic; sie werden nicht überschrieben. Blockierungs- und Herkunftsbeziehungen
liefern keinen Kontext. Widersprüche klärt der Mensch.

Das Feld `epic_context` enthält diesen Epic-Kontext. Es gibt
kein zusätzliches Pflichtfeld und keine automatische Bewertung, ob ein Text
das Epic inhaltlich ausreichend erklärt.

Das optionale Feld enthält einen nichtleeren Text mit höchstens 600 Zeichen.
Fehlerhafte Hinweise, nicht lesbare Eltern, mehrdeutige Eltern und Zyklen
verhindern eine unvollständige Übergabe. Eltern ohne Hinweis bleiben
stumm; ihre Beschreibungen, Notizen und Kommentare werden nicht übernommen.

Beispiel: `ki-dev-ablauf-zip` bündelt die Handoff-Vorgänge. In der
Übergabe für sein Kind `ki-dev-ablauf-prx` erscheint automatisch:

> Epic-Hinweis (ki-dev-ablauf-zip): Experimenteller „mensch-dev loop“ …

Der Hinweis wird einmal am Epic gepflegt, nicht in jedem Kind verknüpft.

### Pflichtwerte

Immer: `id`, `title`, `description` als nichtleere Strings.

| Zustand | zusätzlich |
| --- | --- |
| `map`, `map.review`, `graph`, `graph.review`, `materialize` | `metadata.handoff.source_refs` |
| `materialize.review` | `metadata.handoff.source_refs`, `acceptance_criteria`, `design` |
| `investigate`, `investigate.review` | `metadata.handoff.source_refs` |
| `implement`, `implement.review` | `acceptance_criteria`, `design` |

Ein formal unvollständiger Bead wird vor der ersten Übergabe des Laufs
abgewiesen. `map`, `graph`, `materialize` und `investigate` brauchen
Quellenverweise in den Metadaten. Bei `implement` und `implement.review`
sind die Metadaten optional.
`design` soll die relevanten Schnittstellen/Code-Einstiege und die
konkreten Prüfaufträge enthalten. Das Werkzeug prüft nur Vorhandensein und
Typ, nicht die inhaltliche Ausführungsreife.

### Metadatenbeispiel

```json
{"handoff": {"source_refs": ["docs/design/protokoll-a.md#L12-L40", "bd:projekt-karte"]}}
```

Setzen mit z. B.
`bd update projekt-42 --metadata '{"handoff":{"source_refs":["docs/design/protokoll-a.md#L12-L40","bd:projekt-karte"]}}'`.
`source_refs` ist eine nichtleere Liste nichtleerer Strings: relative
Dateipfade mit Fundstelle oder `bd:`-IDs. Sie werden nur als Text
weitergegeben, nicht aufgelöst und nicht auf Vollständigkeit geprüft.

## Antworten im Review-Muster

Die Ops des Review-Musters (`ki_dev.flow_ops.review`) deuten die
Antworten je Zustandsart; jede Antwort ist ein JSON-Objekt:

| Zustand | Antwort | Ereignis |
| --- | --- | --- |
| `P`, `P.correction` (Schreiben, Korrektur) | `{}` oder `{"feedback": "…"}` | `done` |
| `P`, `P.correction` | `{"event": "blocked", "feedback": "…"}` | `blocked → P.blocked` (auch nach Dateiänderungen, ohne Vorlauf und Review) |
| `P.blocked` | `{"event": "accept"}` oder `{"event": "correct"}` | Lauf ohne Integration beenden oder Schreiben in `P` fortsetzen |
| `P.review` | `event`, `detail` und `requirement_ref` sind Pflicht. Bei deklarierten Prüffragen wie in `implement.review` sind auch `answers` und `observations` Pflicht. Optional `preflight_args`/`preflight_skip` bei Nicht-PASS. | das Urteil |
| `P.decision` (Mensch) | `{"event": "accept"}` (bzw. `approve` mit Finalisierung, `correct`, `source`) | das genannte; `approve` nur nach vollständigem grünem Vorlauf |

Die Übergaben für Schreiben und Korrektur nennen ihr Format am Ende
(`turns/answer-done.txt`), die des Reviews das Urteil
(`turns/answer-json.txt`). Beim Executor `manual` gibt der Mensch die
Antwort mit `ki-dev -f ABLAUF resume RUN --answer ANTWORT_JSON` weiter.

Am Quellhalt `source` endet der bisherige Lauf ohne Integration.
`imported` bezeichnet im Ablauf den Weg zu einer neuen Kartierung.
Der Ausführer weist `resume` am Quellhalt auch mit `imported` als
Antwort ab. Ergänze die Sitzung als Quelle zur bestehenden Karte und
starte mit `ki-dev -f map start KARTE` einen neuen Lauf.

Die Schreibantwort darf optional `event` nennen: erlaubt sind die aus dem
Zustand führenden Ereignisse. Ohne `event` gilt `done`. Bei `blocked` ist
eine nichtleere Rückmeldung Pflicht; ungültige Ereignisse oder Rückmeldungen
sind Protokollfehler. `P.blocked` benötigt kein Review-Urteil und zeigt die
Rückmeldung auch nach Wiederaufnahme. `correct` führt in die bisherige
Schreibsitzung zurück; die Entscheidung steht im Bead. Für eine neue
Quelle: `accept`, dann Planung außerhalb dieses Laufs. `source` ist hier
kein zulässiges Ereignis.

**Rückmeldung.** `feedback` ist die Rückmeldung des Schreibagenten: nur,
was nicht aus Diff und Prüfergebnissen hervorgeht. Sie erscheint in der
nächsten Nachricht als unbestätigte Aussage (nicht geprüft, kein Beleg,
Zeilen mit `| ` zitiert, Steuerzeichen entfernt). Grenze:
`[tool.ki-dev.handoff] feedback_max_chars` in `pyproject.toml`, eine
positive ganze Zahl (Standard 600, auch ohne Datei), Unicode-Zeichen
einschließlich Leerraum; eine Phase kann eine eigene Grenze setzen. Leer,
zu lang oder ungültig konfiguriert wird abgewiesen, nie gekürzt.

**Urteil.** Die Review-Antwort folgt dem gemeinsamen Vertrag
(`src/ki_dev/review_decision.py`). In `implement` beantwortet `answers`
jede in `flow/implement.toml` deklarierte Prüffrage unter ihrer ID mit
einem nichtleeren Text. `observations` ist eine Liste nichtleerer Texte
zu Befunden außerhalb der Abnahmekriterien. Ohne solche Befunde ist die
Liste leer. Beide Felder sind auch bei `PASS` Pflicht.

Das Beispiel fordert in `implement.review` eine Korrektur zu `AC2`.

```json
{
  "event": "fix",
  "detail": "Test für leere Eingabe fehlt",
  "requirement_ref": "AC2",
  "answers": {
    "invalid_input": "Die Eingabegrenze weist leere Eingaben ab. Dafür fehlt ein Test.",
    "fake_only": "Die vorhandenen Tests verwenden die echte Klasse.",
    "open_notes": "Alle Hinweise aus dem Auftrag sind berücksichtigt.",
    "out_of_scope": "Alle Änderungen sind vom Auftrag gedeckt."
  },
  "observations": []
}
```

`event` ist `PASS` oder eine Befundklasse (`fix`, `source`, `decision`);
das Urteil (`CHANGES`, `NEEDS_DECISION`) folgt aus der Klasse.
Nicht-PASS braucht `detail`. `requirement_ref` ist immer vorhanden: bei
`fix` `"AC<n>"` (ohne gültige Referenz wird daraus `decision`), sonst
`null`. Zeilen `N.` in `acceptance_criteria` ergeben `AC1..ACn`, ohne
Nummerierung ist das ganze Feld `AC1`; eine Nummerierung mit Lücke oder
Doppel ist ein formaler Mangel. Ungültiges JSON, fremde Felder,
`escalate` oder verletzte Feldregeln werden mit Feldpfad abgewiesen, ohne
Rohwerte.

| Antwort | nächste Übergabe | Kante |
| --- | --- | --- |
| `fix` mit gültigem `AC<n>` | Schreibagent (bisherige Sitzung) | `fix → P.correction` |
| `fix` ohne/mit fremdem `AC` | Mensch, als `decision` | `decision → P.decision` |
| `source` | Mensch | `source → source` |
| `decision` | Mensch | `decision → P.decision` |
| `PASS` | Mensch | `PASS → finished`; in `implement` weiter mit `implement.freeze` |

**PASS nach dem Vorlauf.** In `implement` trägt die Kante `PASS`
den Wächter `full_checks` (kein Teillauf) und deklariert die Tatsachen
des Vorlaufs als Eingabe (`facts` aus `implement.preflight`). Nach einem
Teillauf (`"facts": []`) weist der Wächter PASS ab. Die vier
Maschinenschritte danach sind freeze, finalize_history, verify und
integrate.

**Begrenzte Prüfsteuerung des Reviewers.** Bei jedem Ereignis außer
`PASS` darf die Review-Antwort den Prüfumfang der nächsten Runde
vorschlagen (`"preflight_args": {"tests": "-k test_review"}`,
`"preflight_skip": {"lint": "nur Doku geändert"}`). ki-dev prüft die
Werte mit denselben Regeln wie die Optionen gegen die
Vorlauf-Konfiguration und gibt sie in der Nachricht an den Umsetzer aus;
anwenden tust du sie, indem du sie beim nächsten `resume` als Optionen
mitgibst. Nie bei `PASS` (ein PASS braucht den Volllauf).

### Daten von weiter vorn (`input`)

Eine Übergabe oder Kante kann Laufdaten brauchen, die ein früherer
Zustand liefert. Der Ablauf deklariert sie mit ihrer Herkunft:

```toml
[[state]]
id = "summary"
kind = "work"
operation = [{ do = "turn", template = "summary", input = { report = "work" } }]
```

Im Review-Muster brauchen die Standardübergaben von `P.decision` und
`P.correction` das Urteil (`input = { verdict = "review" }`, lokale Namen).
So bleiben Befund und Kriterienreferenz bei Wiederaufnahme und nach
`P.decision --correct--> P.correction` erhalten. Der eigene Haltezustand
`P.blocked` liest nur die Rückmeldung der Schreibantwort und verlangt kein
Review-Urteil.

Die Review-Übergabe in `implement` braucht Tatsachen und Bericht des
Vorlaufs (`[phase.input]`), die Kante `PASS` dort die Tatsachen. Fehlt eine
deklarierte Eingabe, nennt der Fehler Name und Herkunft. Die Eingabe gilt
für die Übergabe bzw. Kante, nicht für die Antwort auf sie.

### Folgenachricht nach einer Korrektur

Die Kante `P.correction --done-->` bestimmt die Nachricht selbst: eine
kurze Folgenachricht in die bisherige, vom Autor getrennte
Review-Sitzung (Reviewziel, Bead, Prüfauftrag, Bericht, Rückmeldung),
keine zweite Rollenübergabe; eine frische Sitzung bekommt die Übergabe
von `P.review`. In `implement` läuft vorher der Vorlauf:

| Ablauf | Ergebnis | Empfänger |
| --- | --- | --- |
| `implement` | Vorlauf fehlgeschlagen (Korrektur, Prüfung, Start, Timeout, Artefakt) | Umsetzer: Reparaturnachricht mit Befund und Grenze der Rückmeldung |
| `implement` | Vorlauf bestanden | bisherige Review-Sitzung: Korrekturen und betroffene Kriterien samt Regressionen erneut prüfen, Prüfbericht beigefügt |
| `map`, `graph`, `materialize` | ohne Vorlauf | dieselbe Review-Sitzung: erneute, phasengerechte Prüfung |

`checks_partial` erreicht das Review, aber kein PASS.

### `--preflight-args`/`--preflight-skip`: Teillauf mit begründetem Umfang

Scheitert der Vorlauf an einem unabhängigen Test, hängt `--preflight-args
NAME=ARGS` an `resume` die Argumente an die Prüfung `NAME` an;
`--preflight-skip NAME=GRUND` lässt sie begründet aus. `pyproject.toml`
bleibt unverändert:

```bash
ki-dev -f implement resume RUN --answer '{}' \
  --preflight-args 'tests=-k "not langsam"'
ki-dev -f implement resume RUN --answer '{}' \
  --preflight-skip 'lint=nur Doku geändert'
```

`ARGS` wird wie in einer Shell zerlegt und hat keine Längengrenze. `GRUND`
ist einzeilig, nichtleer und höchstens 200 Zeichen lang. Beide Optionen sind
wiederholbar (je Prüfung einmal), gelten nur für einen Ablauf, der den
Vorlauf bindet, und nur für Prüfungen, nie für Korrekturen. Vor jeder
Schreibwirkung abgewiesen werden: fehlendes `=`, leerer Name, leere `ARGS`,
ungültiger `GRUND`, unvollständiges Quoting, NUL/CR/LF, doppelte Prüfung,
dieselbe Prüfung in beiden Optionen, unbekannter Name oder Name einer
Korrektur (die Meldung nennt die vorhandenen Prüfungen).

Jede Angabe macht den Lauf zum **Teillauf**. Er erlaubt ein Zwischenreview,
aber keinen PASS: Bericht und Folgerunde enthalten den Absatz `TEILLAUF`, die
Folgerunde verlangt die stärkste Befundklasse statt `PASS`. Ein PASS braucht einen
vollständigen Vorlauf ohne diese Optionen. Drei Dinge bleiben getrennt:

| Begriff | Bedeutung | Folge |
| --- | --- | --- |
| `valid` | alle gelaufenen Befehle bestanden | sonst Nachricht an den Umsetzer |
| `partial` | Zusatzargumente oder Auslassungen | kein PASS |
| Ausführungsfehler | Vorlauf nicht kontrolliert abgeschlossen | Reparaturnachricht statt Übergabe |

Die Angaben bleiben sichtbar: Ergänzte Zeilen tragen `[ergänzt per
--preflight-args]`, ausgelassene stehen als `SKIPPED` mit Grund im Bericht.
Das Prüfartefakt nennt `added_args`, `skip_reason` und `partial`.

### Review-Zustände

Beim Executor `manual` startest du die frische Review-Sitzung selbst.
Optional kannst du dafür ein anderes Modell oder einen anderen Anbieter
wählen – kein Anbieter ist vorgeschrieben, und es gibt **keine Garantie
unabhängiger Fehler**: Ein anderes Modell kann dieselben Lücken übersehen.

| Review-Zustand | zusätzliche Pflichtfelder | deterministischer Vorlauf |
| --- | --- | --- |
| `map.review` | `metadata.handoff.source_refs` | nein |
| `graph.review` | `metadata.handoff.source_refs` | nein |
| `materialize.review` | `metadata.handoff.source_refs`, `acceptance_criteria`, `design` | nein |
| `investigate.review` | `metadata.handoff.source_refs` | nein |
| `implement.review` | `acceptance_criteria`, `design` | ja (davor `implement.preflight`) |

Nur `implement` bindet den deterministischen Vorlauf aus
[`ops/checks/preflight.py`](../src/ki_dev/ops/checks/preflight.py)
(Operation `checks`, eingesteckt von den Ops des Musters); `map`, `graph`
und `materialize` sind reine, lesende Quellenprüfungen ohne Prozessaufrufe
und ohne `pyproject.toml`. Für `materialize` gilt zusätzlich: Es reicht
nicht, den fertig materialisierten Auftrag gegen sich selbst zu prüfen –
das Review vergleicht ihn gegen die ursprünglichen, bestätigten
Nutzeranforderungen und Quellen und gibt bei fehlender Quelle
`NEEDS_DECISION` statt eines Freibriefs für formal gefüllte Felder.

Jede produktive Übergabe nennt am Ende die Folgeschritte laut Ablauf.
Die Reviews geben `PASS` oder die stärkste Befundklasse aus, nennen
Befunde mit Quellen-/Anforderungsbezug, konkreter Abweichung und betroffenem
Abschnitt und starten selbst weder Prüfwerkzeuge noch Folgemodelle. Ein
Review hat keine automatische Autorität gegenüber dem vorangegangenen Agenten
und schließt nichts automatisch; `PASS` gilt nur für den vom Menschen
zugeordneten Arbeitsstand/Scope, und unentscheidbare Konflikte entscheidet
der Mensch. Es gibt keine erzwungene Review-Kette: Nach jedem produktiven
Schritt folgt ein Review, nach einer substanziellen Korrektur nur eine
erneute Prüfung der betroffenen Kriterien.

## Laufbasis vor der ersten Schreibübergabe

Beim Ablauf `implement` wird die Laufbasis vor dem ersten
Schreib-Turn erfasst. Sie umfasst den Git-Commit und, in einem
Beads-Projekt, die Dolt-Referenz. Vorläufe vergleichen das kumulierte
Ergebnis mit dieser Grenze. Ein Commit des Workers verschiebt sie
nicht.

Ein `PackageRunner` erfasst fehlende deklarierte Eingaben beim Start
über den Ops-Katalog und speichert sie vor der ersten Übergabe in
seinen Laufdaten. `resume` verwendet die gespeicherten Eingaben.
Eine ausdrücklich mitgegebene Laufbasis hat Vorrang.
