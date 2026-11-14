# Aufträge und Status

[Zur Übersicht](ausfuehrer.de.md)

## Auftragsbindung für CHANGES

`acceptance_criteria` ist eine nichtleere, eindeutige Liste bestehender
Anforderungen; sie ist Teil des unveränderlichen Auftrags und bleibt
über Korrekturen und Resume stabil. Der Reviewer erhält sie durchnummeriert
als `AC1`, `AC2`, ... und muss ein `fix` (Urteil `CHANGES`) an genau eine
davon binden.

`event` ist ein Review-Ereignis von `implement.toml`: `PASS`
oder eine Befundklasse (`fix`, `decision`, `escalate`); das Urteil folgt
aus `finding_class`:

```json
{"run_id":"run-42","round_id":2,"event":"fix","detail":"...","requirement_ref":"AC1",
 "answers":{"invalid_input":"...","fake_only":"...","open_notes":"...","out_of_scope":"..."},
 "observations":["..."]}
```

- **`fix` ohne bekannte Referenz** (fehlend, leer oder unbekannt): wird
  nicht als Reparaturauftrag übernommen, sondern automatisch zu `decision`
  (`NEEDS_DECISION`) umgewandelt. Mehrdeutige Anforderungen oder eine
  strengere neue Interpretation brauchen eine menschliche Klärung statt
  einer automatisch gestarteten weiteren Baurunde.
- **Was geprüft wird:** nur die technische Referenz, nicht die inhaltliche
  Berechtigung der Beanstandung. Ein Quelltext-Diff allein ist dabei kein
  Ablehnungsgrund.
- **Andere Ereignisse** (`PASS`, `decision`, `escalate`): dürfen kein
  `requirement_ref` setzen.
- **Auftragserweiterung:** Eine freigegebene echte Erweiterung braucht
  einen neuen, gesondert gestarteten Lauf mit erweiterten
  `acceptance_criteria` statt einer stillen Erweiterung des laufenden
  Auftrags.

### Prüffragen und Beobachtungen

Ein Review kann nur ablehnen, was ein Kriterium trägt; was daneben
auffällt, ginge sonst in einem gekürzten `detail` unter. Deshalb hat die
Antwort zwei weitere Pflichtfelder:

- `answers` beantwortet jede Prüffrage aus `[review_question.*]` in
  `implement.toml`. Fehlt eine Antwort, ist das ein Vertragsfehler; die
  Frage lässt sich nicht still überspringen.
- `observations` nennt je Eintrag einen Mangel, den weder Kriterien noch
  Auftragstext tragen (sonst `[]`). Beobachtungen lenken den Ablauf
  nicht: Ein `PASS` mit Beobachtungen integriert. Die Ausgabe von `start`
  und `resume` nennt sie als `observations`. Du entscheidest vor
  `bd close`, nichts schließt den Bead automatisch. Soll eine Beobachtung
  verbindlich werden, wird sie Kriterium eines neuen Auftrags.

`history` zeigt beide Felder vollständig unter der Review-Antwort: Die
Probe auf `bed689c` zeigte, dass ein Mangel auch nur in `answers` stehen
kann. Nach der Integration nennt es die Zahl offener Beobachtungen.

Claude und Codex bekommen das Schema über die CLI
([cli-adapters.md](cli-adapters.md#antwortschema)), ohne die Regeln
zwischen den Feldern; die prüft ki-dev danach in jedem Fall. Der
Worker-Vertrag bleibt ohne erzwungenes Schema.

### Form der Abnahmekriterien

`-f implement` liest den Bead nur mit nummerierten Kriterien, bei Start
und `resume`, auch bei nur einem:

```text
1. 85000 / 92 %: stopped, ask läuft 0-mal
2. [error] cost_usd -1 im Ledger: stopped mit Lücke, keine Ausnahme
3. [real] AgentSession ruft den echten Adapter
```

Mindestens ein Kriterium beginnt mit einer Marke aus `criteria_markers`
(`[error]`); ohne Fehlerfall ausdrücklich: `[error] entfällt: nur Doku`.

- ki-dev prüft die Form, nicht den Inhalt.
- `[real]` wird nicht erzwungen, weil ki-dev nicht erkennt, ob ein Auftrag
  eine neue Schnittstelle einführt.
- Die Prüfung gehört langfristig in die Beads-Schicht und bleibt hier auch
  danach, weil nicht jeder Bead durch einen Lint gegangen sein muss.

### Notizen des Beads

`-f implement` übernimmt `notes` als gekennzeichneten Hinweisblock in den
Auftrag; Umsetzer und Review sehen ihn.

- **Notizen binden nicht:** Eine Ablehnung stützt sich nur auf Kriterien;
  nicht Umgesetztes nennt der Review in `answers.open_notes` und
  `observations`. Eine verbindliche Anforderung gehört in die Kriterien,
  nicht in die Notizen.
- **Unterschied zu `step`:** Der Baubericht liegt dem Review hier ohnehin
  vor. Die Übergaben von `step` übernehmen Notizen bewusst nicht
  ([step.de.md](step.de.md#grenzen)).

## Statusabfrage ohne Fortschreiben

```bash
ki-dev -f implement status run-42
```

Liest Status, Phase und Runden-ID aus dem zuletzt gespeicherten
Datensatz, ohne Bau/Review/Resume auszuführen und ohne eine Datei zu
schreiben.

- **Ganzer Stand:** Der Datensatz wird je Schritt über `os.replace`
  ersetzt; ein Leser sieht deshalb auch bei aktivem Schreiber immer einen
  ganzen Stand.
- **Fehler:** Fehlt der Lauf oder verletzt sein Datensatz das Schema,
  meldet das Kommando das eindeutig (mit Feldpfad) statt eines erfundenen
  Platzhalterstatus.
- **Altläufe:** Läufe aus der Zeit mit LangGraph-Checkpoint sind nicht
  fortsetzbar; das Kommando sagt das ausdrücklich.

```bash
ki-dev -f implement history run-42
```

Erzählt denselben Lauf für Menschen aus seinen Artefakten: je Runde die
geänderten Dateien, die Prüfergebnisse und die Antwort des Reviews,
danach den Abschluss. Gelesen wird nur; je Runde zählt der letzte Versuch
einer Operation.

## Ereignisprotokoll je Übergang

Jeder genommene Übergang steht als eine Zeile in
`<runs>/<RUN_ID>/events.jsonl`, mit seiner Region: `ablauf` (Namen des
Ablaufs) oder eine Region des Laufs (`operation`, `halt`,
`runner/run.toml`):

```json
{"line": 12, "region": "ablauf", "seq": 7, "ts": "…", "flow": "implement", "run": "run-42", "state": "controller_step", "event": "fix", "target": "worker_step_prepare", "cond": ["checked_result"], "actions": ["begin_correction", "drop_result"], "escalation": null, "actor": "Controller (Review-Sitzung)", "adapter": "codex-cli"}
{"line": 13, "region": "operation", "seq": 7, "ts": "…", "flow": "run", "run": "run-42", "state": "idle", "event": "hold", "target": "prepared", "cond": ["is_running"], "actions": ["hold_operation"], "escalation": null, "actor": null, "adapter": "ki-dev"}
```

Die Felder:

- **`line`** zählt alle Zeilen; nach einem Absturz wird dieselbe Zeile
  nicht doppelt geschrieben.
- **`seq`** ist die Revision des Ablaufs: nach einer Ablaufkante die neue,
  bei einer Kante des Laufs die, in der sie stattfand. So steht der
  Verlauf des Laufs (Operationen, Pausen, Antworten) neben dem des
  Ablaufs, ohne dessen Zählung zu stören.
- **`adapter`** nennt, wer das Ereignis brachte: bei einer Übergabe der
  Executor, der antwortete (etwa `manual`), sonst `ki-dev`.

Neuer Lauf im selben Protokoll (`start` mit `again`):

- Davor steht die Zeile `lauf --@start--> lauf` (Region `lauf`): Die
  Regionen des Laufs beginnen wieder im Anfangszustand.
- Beginnt der neue Lauf im selben Ablauf an anderer Stelle, als der alte
  hielt, folgt `letzter Halt --@jump--> Start`.

`check_conformance` (`src/ki_dev/runner/events.py`) gleicht jede Region
gegen ihre Definition ab: den Ablauf gegen das Paket, `operation` und
`halt` gegen `runner/run.toml`; der Neubeginn ist konform, ein Sprung
nicht.

XES (IEEE 1849) ist bewusst nur ein möglicher späterer Export; die Felder
lassen sich direkt abbilden.
