# Manuelle Arbeitsübergaben mit `ki-dev -f ABLAUF step`

`step` ist ein zustandsloser Haltepunkt vor einer Übergabe an einen
Executor: Debug und Spielplatz für Abläufe. Jedes Paket hat den Befehl;
der Ablauf kommt wie bei `-f` aus Name oder Pfad
([`map`](../src/ki_dev/flow/map.toml), [`graph`](../src/ki_dev/flow/graph.toml),
[`materialize`](../src/ki_dev/flow/materialize.toml),
[`implement`](../src/ki_dev/flow/implement.toml) oder ein
eigener Ablauf mit `ops`).

```bash
ki-dev -f ABLAUF step BEAD_ID ZUSTAND [ZUSTAND=DATEI ...]
```

- **ZUSTAND** ist ein Zustand mit Übergabe an einen Executor (`turn` oder
  `ask`); `ki-dev flow show ABLAUF` zeigt sie. Ein Zustand ohne Übergabe
  (etwa der Vorlauf `implement.preflight` oder `finished`) ist Exit 2.
- **Ohne Antwort für ZUSTAND** gibt step dessen Übergabe aus.
- **Mit `ZUSTAND=DATEI`** hat ZUSTAND geantwortet: die Datei ist, was
  sonst der Agent zurückgibt. Dieselben Ops des Pakets prüfen und deuten
  sie (z. B. Review-Urteil `fix`), der Ablauf wählt die Kante wie beim
  Ausführer, step fährt Maschinenzustände wie den Vorlauf selbst und gibt
  die nächste Übergabe aus oder, am Ende, die Nachricht der letzten Kante.
- **Weitere `ZUSTAND=DATEI`** liefern Daten von weiter vorn: die Datei ist
  die Antwort dieses Zustands (bei einer Katalogoperation wie dem Vorlauf
  ihr Ergebnis). Was eine Übergabe oder Kante davon braucht, deklariert
  der Ablauf mit Herkunft (`input`, siehe
  [Daten von weiter vorn](#daten-von-weiter-vorn-input)); fehlt eine
  Eingabe, ist das Exit 2 mit Name und Herkunft.
- `DATEI` `-` liest stdin (höchstens einmal je Aufruf); eine Antwort hat
  höchstens 20000 Zeichen, nie gekürzt.

```bash
ki-dev -f map step projekt-42 map                          # Übergabe an den Kartierungsagenten
ki-dev -f map step projekt-42 map.review                   # Übergabe an das Review
ki-dev -f map step projekt-42 map.review map.review=review.json
                                                           # Urteil fix → Übergabe an die Korrektur
ki-dev -f map step projekt-42 map.correction map.correction=done.json
                                                           # Korrektur erledigt → Folgenachricht an das Review
ki-dev -f implement step projekt-42 implement implement=done.json
                                                           # Umsetzung erledigt → Vorlauf → Review
```

**Zustandslos.** Jeder Aufruf fährt einen Lauf, der nur für diesen Aufruf
besteht (`runner/package.py`, Ablauf als Region der Lauf-Maschine
`runner/run.toml`, Ablage in einem temporären Verzeichnis); gespeichert
wird nichts, kein Halt, kein Versuch, kein Protokoll. Gleiche Eingabe gibt
gleiche Ausgabe (der Prüfbericht trägt seinen Zeitstempel). Es gibt keine
Versuchskennung (`attempt`): sie bände eine Antwort an einen Lauf, den es
nicht gibt.

**Der Mensch ist verantwortlich.** step gleicht nichts mit dem Stand des
Repos ab und erinnert keinen früheren Aufruf. Welche Antworten du
mitgibst und ob sie zum Arbeitsstand passen, entscheidest du; step prüft
sie nur formal, wie der Ausführer es bei einem Agenten täte, und errät
nichts (Programmierleitlinie: Fallbacks verdecken keine Fehler).

**Ops des Pakets.** Was eine Antwort bedeutet, welche Katalogoperationen
(Vorlauf) eingesteckt werden und welche Eingaben eine Übergabe braucht,
liefern die Ops des Pakets: das Modul `ops` des Ablaufs mit
`package_ops(flow)` (Schnittstelle `src/ki_dev/step/package.py`); für alle
Abläufe auf dem Review-Muster nennt der Katalog
`flow/patterns/review.toml` einmal `ki_dev.flow_ops.review`. step kennt
weder Zustandsarten noch Ereignisse eines Musters.

**Transport.** step und `ki-dev -f implement` übergeben an den Boten über
dieselbe Funktion des Adapters `manual` (`ki_dev.adapter.manual.send`);
gerendert wird jede Übergabe vom Ausführer (`ki_dev.runner.turns`) aus
der Deklaration im Ablauf: Vorlage und Kontextbausteine je Zustand oder,
wenn die Kante sie bestimmt, je Übergang. step liest den Bead nur
(`bd --readonly show BEAD_ID --json`, Frist 10 s) und startet keinen
Agenten; du startest die Sitzung selbst und fügst den Text dort ein.
Läuft ein Aufruf durch den Vorlauf, führt dieser konfigurierte Befehle aus
(siehe [Vorlauf](#deterministischer-vorlauf-vor-der-review-übergabe)).

Die Basisübergabe ist standardmäßig auf 4000 Unicode-Zeichen
begrenzt (`base_max_chars` in `pyproject.toml`). Leitlinien und
Prüfbericht zählen nicht mit. Details stehen unter
[Grenze der Basisübergabe](step-kontext.de.md#grenze-der-basisübergabe).

Die Ausgabe ist unfarbiger Klartext ohne Zeilenumbruch nach
Terminalbreite; sie lässt sich umleiten (`… > uebergabe.txt`).
`ki-dev -f map step --help` fasst das auf Deutsch zusammen. Die Daten
heißen weiter „Übergabe“ (`handoff`): `metadata.handoff`, die
pyproject-Abschnitte `tool.ki-dev.handoff.*` und Artefakte unter
`.local/handoff/`.

Ohne Ablaufposition bleiben zwei Formen von `ki-dev step`: `local`
(freie Sitzung) und `map --agent … --session …`
([Sitzung als Quelle](#sitzung-als-quelle-step-map)). `ki-dev step BEAD`
und die früheren Optionen `--step`, `--review-of`, `--next-turn`,
`--feedback-file` und `--decision-file` gibt es nicht mehr (Exit 2, kein
Alias).

## Freie lokale Sitzung (`step local`)

```bash
ki-dev step local > uebergabe.txt
```

Für Sitzungen ohne Auftrag aus Beads. Der Aufruf braucht weder Bead noch
Datenbankverbindung noch `bd` im PATH und schreibt nichts. Mit `--agent`,
`--session` oder `--title` kombiniert endet er mit Exit 2.
Die Ausgabe besteht aus einer festen kurzen Basis (`Schritt: local`) und dem
gesonderten Leitlinienblock mit den allgemeinen Abschnitten (`common`) aller
Regelquellen (siehe [Mitgelieferte Leitlinien](#mitgelieferte-leitlinien));
die phasenspezifischen Abschnitte gehören nicht dazu. Die Basisgrenze
(`base_max_chars`) gilt nur für die Basis; Leitlinienquelle fehlt: Exit 1,
ungültig: Exit 2.

Es ist keine Planungsrolle gewählt: Die Übergabe nennt nur Lesebefehle
(`bd show/ready/prime`) und keine Aufforderung zu `--claim` oder `close`. Eine
ausdrücklich wählbare Planungsrolle gibt es nicht; wer Beads-Status ändern
soll, sagt das in der Sitzung selbst.


## Weitere Kapitel

- [Pflichtfelder und Antworten](step-antworten.de.md)
- [Übergaben und Vorlauf](step-uebergaben.de.md)
- [Kontext und Grenzen](step-kontext.de.md)

<a id="pflichtfelder-je-schritt"></a> [Pflichtfelder je Schritt](step-antworten.de.md#pflichtfelder-je-schritt)

<a id="geerbte-epic-hinweise"></a> [Geerbte Epic-Hinweise](step-antworten.de.md#geerbte-epic-hinweise)

<a id="pflichtwerte"></a> [Pflichtwerte](step-antworten.de.md#pflichtwerte)

<a id="antworten-im-review-muster"></a> [Antworten im Review-Muster](step-antworten.de.md#antworten-im-review-muster)

<a id="daten-von-weiter-vorn-input"></a> [Daten von weiter vorn (`input`)](step-antworten.de.md#daten-von-weiter-vorn-input)

<a id="folgenachricht-nach-einer-korrektur"></a> [Folgenachricht nach einer Korrektur](step-antworten.de.md#folgenachricht-nach-einer-korrektur)

<a id="--preflight-args--preflight-skip-teillauf-mit-begründetem-umfang"></a> [`--preflight-args`/`--preflight-skip`: Teillauf mit begründetem Umfang](step-antworten.de.md#--preflight-args--preflight-skip-teillauf-mit-begründetem-umfang)

<a id="metadatenbeispiel"></a> [Metadatenbeispiel](step-antworten.de.md#metadatenbeispiel)

<a id="fehlende-felder-und-fehlerfälle"></a> [Fehlende Felder und Fehlerfälle](step-uebergaben.de.md#fehlende-felder-und-fehlerfälle)

<a id="ablauf-in-wenigen-minuten"></a> [Ablauf in wenigen Minuten](step-uebergaben.de.md#ablauf-in-wenigen-minuten)

<a id="zustände-und-befundklassen"></a> [Zustände und Befundklassen](step-uebergaben.de.md#zustände-und-befundklassen)

<a id="sitzung-als-quelle-step-map"></a> [Sitzung als Quelle (`step map`)](step-uebergaben.de.md#sitzung-als-quelle-step-map)

<a id="deterministischer-vorlauf-vor-der-review-übergabe"></a> [Deterministischer Vorlauf vor der Review-Übergabe](step-uebergaben.de.md#deterministischer-vorlauf-vor-der-review-übergabe)

<a id="grenze-der-basisübergabe"></a> [Grenze der Basisübergabe](step-kontext.de.md#grenze-der-basisübergabe)

<a id="mitgelieferte-leitlinien"></a> [Mitgelieferte Leitlinien](step-kontext.de.md#mitgelieferte-leitlinien)

<a id="agentsmdclaudemd-leer-und-lokal-geschützt"></a> [`AGENTS.md`/`CLAUDE.md` leer und lokal geschützt](step-kontext.de.md#agentsmdclaudemd-leer-und-lokal-geschützt)

<a id="grenzen"></a> [Grenzen](step-kontext.de.md#grenzen)
