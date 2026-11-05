# Ausführer: `ki-dev -f implement`

Der Ausführer fährt einen deklarativen Ablauf
([`src/ki_dev/flow/implement.toml`](../src/ki_dev/flow/implement.toml)) bis zum
nächsten Halt. Ein Schritt:

1. die formale Antwort eines Adapters lesen und daraus ein Ereignis machen,
2. mit den Wächtern des Ablaufs die Kante wählen,
3. deren Aktion ausführen und die nächste Eingabe ausgeben,
4. den Datensatz des Laufs atomar ersetzen.

Ein Halt beendet den Prozess, `resume` liest den Datensatz.

- **Keine eigene Topologie:** Welche Operation in welchem Zustand läuft
  (`operation`), welche Korrekturrunde noch erlaubt ist und wohin ein
  Schutzhalt führt, steht im Ablauf. Die Kante wählt python-statemachine
  aus `[statechart]` der Ablaufdatei.
- **Lauf als parallele Statechart** im Gerüst
  (`src/ki_dev/runner/run.toml`): Der Ablauf ist darin eine Region neben
  `operation` (offene Operation) und `halt` (fährt, pausiert, wartet,
  beendet). Eine Eskalation, ein wartender Zustand und das Ende des
  Ablaufs halten den Lauf über die Bibliothek an, nicht über Code.

**Inhalt:** [Profil und Start](#profil-und-start) ·
[Installation](#ki-dev-getrennt-vom-ziel-repository-installieren) ·
[Adapter je Rolle](#adapter-je-rolle) ·
[Worker-Umgebung](#worker-umgebung) ·
[Auftragsbindung](#auftragsbindung-für-changes) ·
[Statusabfrage](#statusabfrage-ohne-fortschreiben) ·
[Ereignisprotokoll](#ereignisprotokoll-je-übergang) ·
[Verbrauchsschutz](#verbrauchsschutz) ·
[Sitzungsübergabe](#kompakte-sitzungsübergabe-statt-unbegrenztem-resume) ·
[Stillstand](#eskalation-bei-stillstand) ·
[Abschluss](#geprüfter-abschluss) ·
[Git und Beads](#git--und-beads-dolt-grenze) ·
[Review-Projektion](#begrenzte-review-projektion)

## Profil und Start

Ein neuer Lauf nimmt den Auftrag aus einem Bead und Rollen, Prüfungen
und Grenzen aus einem Profil:

```bash
ki-dev -f implement proj-42                      # Profil .ki-dev/profiles/default.toml
ki-dev -f implement proj-42 --profile lokal      # .ki-dev/profiles/lokal.toml
ki-dev -f implement proj-42 --adapter review=manual   # Review von Hand
```

`-f NAME` sucht wie `make -f`: `./NAME.toml`, dann die Verzeichnisse aus
`KI_DEV_FLOW_PATH`, dann das mitgelieferte Paket (`ki_dev/flow/`); die
gefundene Datei steht auf stderr.

Die Ablaufdatei nennt in `ops` das Modul, das ihre Befehle umsetzt
(`ki_dev.flow_ops.implement`: `start`, `resume`, `status`, `history`).
Der Ausführer bindet bisher nur das mitgelieferte `implement.toml`; eine
abweichende Datei wird abgewiesen.

Aus dem Bead (Pflichtfelder wie bei `ki-dev -f implement_review step BEAD implement`):
Titel, Beschreibung, Design und die Übersicht der Eltern-Epics werden
`task`, `acceptance_criteria` (nummeriert `1.`, `2.` …) werden `AC1`,
`AC2` …, `sources` ist `bd:BEAD` plus `metadata.handoff.source_refs`.

Das Profil (TOML) enthält alles andere; Auftragsfelder darin sind ein
Fehler:

```toml
workdir = "/absoluter/pfad/zum/repository"
access_profile = "write"

[env]
PYTHONPATH = "/absoluter/pfad/zum/repository/src"

[finalization]
target_workdir = "/absoluter/pfad/zum/sauberen-ziel-worktree"
target_ref = "refs/heads/main"
commit_message = "Geprüfter Abschluss (projekt-42)"
data_mode = "file_proposal"

[worker]
executor = "codex"
session_id = "build-session"
model = "gpt-5.6-terra"
effort = "high"
timeout_s = 180

[review]
executor = "claude"
session_id = "review-session"
model = "sonnet"
effort = "high"
timeout_s = 180

[[tests]]
name = "pytest"
argv = [".venv/bin/python", "-m", "pytest", "-q"]
timeout_s = 900

[limits]
protocol_attempts = 3
worker_attempts = 12
changes_rounds = 5
process_retries = 3

[projection_limits]
max_file_bytes = 16384
max_file_lines = 200
max_total_bytes = 65536
```

Weist ki-dev eine Antwort als Vertragsfehler ab, wiederholt der Ablauf
die Operation (`protocol_attempts`, laufweit); die Wiederholung nennt der
Rolle den Fehler in der Zeile „Vertragsfehler deiner vorigen Antwort“,
bei unlesbarem JSON mit Art und Stelle. Steht die Antwort in genau einem
umschließenden Markdown-Codeblock (```` ```json ````), fällt nur diese
Hülle weg; Text davor oder danach bleibt ein Vertragsfehler.

`session_id` ist optional:

- **Ohne `session_id`** legt ki-dev für die Rolle beim ersten Aufruf eine
  neue Sitzung an und setzt sie in den weiteren Runden fort, auch nach
  `resume` (abgelegt unter `<run>/sessions/<rolle>.json`).
- **Mit `session_id`** setzt ki-dev eine bestehende Sitzung fort; `worker`
  und `review` brauchen dann verschiedene.

Optionale Felder dürfen entfallen; für Grenzen gelten dann die
eingebauten Werte, `data_mode` hat nur den Wert `file_proposal`. Geprüft
wird das Profil per JSON Schema
([`flow_ops/implement/config.py`](../src/ki_dev/flow_ops/implement/config.py)); die
Felder einer Rolle folgen aus dem Transport ihres Executors (siehe
[Executoren](#executoren)). Fehler nennen den Feldpfad, nie den Wert:

```
Profil .ki-dev/profiles/default.toml: worker: fehlende Felder ['model']
```

Der Umsetzer schreibt mit dem Dateizugriff aus `access_profile` (`write`
oder `read`), das Review nur lesend; die Adapter übersetzen das in die
Rechte ihrer CLI ([cli-adapters.md](cli-adapters.md)).

Das Manifest eines Laufs hält Pfad und SHA-256 der Profildatei fest;
`ki-dev -f implement status RUN_ID` zeigt sie unter `profile`.

## ki-dev getrennt vom Ziel-Repository installieren

`ki-dev` braucht eine eigene Python-Umgebung und muss im `PATH` liegen;
Ablaufpakete sucht es im aktuellen Verzeichnis (wie `make`, `bd`).

```bash
# B: ohne Container
pipx install /pfad/zu/ki-dev          # eigenes venv, ki-dev im PATH
cd ~/ziel-repo && ki-dev -f implement BEAD

# A: Ziel-Repository im eigenen Container; den ki-dev-Quellbaum als
#    Volume einbinden (agent-container: Referenzordner), darin
pipx install /references/ki-dev
```

Eine geerbte `PYTHONPATH` (etwa `/workspace/src` im ki-dev-Container)
geht jeder Installation vor: dann läuft der Quellbaum statt der
pipx-Kopie. Die Zeile `Ablauf: …/site-packages/ki_dev/flow/implement.toml`
auf stderr zeigt, welche greift; sonst `env -u PYTHONPATH ki-dev …`.

## Agenten im Container

`[container]` im Profil startet Agenten und `[[tests]]` über
`agent-container --workdir`; `launcher` nennt einen anderen Launcher als die
Kopie aus `make setup-runtime`
([Eigenentwicklung](self-development.de.md#agenten-und-prüfbefehle-im-container)).

## Adapter je Rolle

| `executor` | Felder | Halt |
| --- | --- | --- |
| `claude`, `codex` | `session_id`, `model`, `effort`, optional `timeout_s`, `budget` | Schutzhalt (`execution_stopped`) bei Kontext-/Kontingentgrenze |
| `manual` | – | Eingabe auf stdout, formale Antwort von stdin (Ende mit Strg-D); leere Antwort → `awaiting_input`, danach `ki-dev -f implement resume RUN_ID` |
| `inbox` | – | Eingabe in `<runs>/<RUN_ID>/inbox/*.input.md` → `awaiting_input`; Antwort als `*.answer.md` daneben legen, dann `resume` |
| `mock` | Worker: optional `file`; Review: `answers` (Review-Ereignisse: `PASS`, `fix`, `decision`, `escalate`) | erschöpfte Antwortliste ist ein Prozessfehler |

`--adapter [ROLLE=]NAME` ersetzt den Executor einer Rolle (`worker`,
`review`) oder beider durch einen Executor ohne Sitzungsangaben
(`manual`, `inbox`, `mock`); `claude` und `codex` brauchen Sitzung und
Modell und stehen deshalb im Profil.

- **Beim Start** gilt der Ersatz für den Lauf.
- **Bei `resume`** gilt er nur für diesen Aufruf: Das Manifest bleibt, die
  genommene Kante nennt den Ersatz im Feld `adapter` von `events.jsonl`.

```bash
ki-dev -f implement resume RUN_ID --adapter review=manual   # Review einmal von Hand
``` Der Mensch als Bote ist damit für diesen Ablauf nur ein Adapter;
`ki-dev -f ABLAUF step` gibt dagegen zustandslos einzelne Übergaben
aus (Spielplatz, [step](step.de.md)).

`awaiting_input` ist ein Halt des Ausführers, kein Zustand des Ablaufs
(`AnswerPending` im Adaptervertrag, für jeden Transport gleich):
Der Lauf bleibt im aktuellen Zustand (`worker_step` bzw.
`controller_step`), die Operation bleibt offen und läuft nach der Antwort
erneut. `manual` und `inbox` deklarieren keine Messung; ki-dev bucht
für den Boten nichts.

Eine Entscheidung (`waiting_decision`, Zustand des Ablaufs) und eine Pause
(`paused_interactive`, Halt des Laufs nach einer Eskalation) setzt dagegen
erst eine Entscheidung des Menschen fort:

- **Entscheidung:** über die Kante `resume_requested` zum Controller.
- **Pause:** im Ablaufzustand, in dem eskaliert wurde (der Ablauf hat sich
  nicht bewegt).

Danach nimmt der Ablauf `decision_taken` (`reset_corrections`): Die
Korrekturrunden (`changes_rounds`,
`safety_limits.max_failed_corrections`) beginnen neu, auch wenn leere
Versuche des Umsetzers sie vor dem Halt verbraucht haben. Laufweite
Grenzen (Versuche, Aufrufe, Tokens) zählen weiter.

So entscheidet der Mensch:

- **Auftrag:** im Bead (`bd update BEAD --acceptance …`);
  `ki-dev -f implement resume RUN_ID` liest ihn neu, der geänderte
  Auftrag ersetzt die Kopie im Lauf.
- **Umgebung, Vorgehen:** Was nicht in den Bead gehört, gibt
  `--answer "…"` mit; beides geht zusammen.
- **Nachweis:** Jede Entscheidung bleibt in den Laufdaten (`decisions`)
  und steht bis zum Ende des Laufs im Prompt von Review und Umsetzer, mit
  alter und neuer Fassung geänderter Kriterien.
- **Ohne Änderung und ohne Antwort** weist `resume` ab, denn dieselbe
  Frage stünde erneut an.

Beads-Änderungen sind kein Ergebnis des Laufs, und niemand übernimmt sie
ungesehen. Weicht der Beads-Stand von der Laufbasis ab, startet `resume`
keinen Agenten, zeigt das Diff und verlangt `--accept-beads STAND`, auch
beim geänderten Auftrag und bei Beads außerhalb des Auftrags. Die
Bestätigung rückt die Beads-Grenzen auf genau diesen Stand und bleibt
samt Diff unter `handoff/beads-accepted-STAND.json`; der Mensch
verantwortet sie.

Vollständig offline vorführen: `scripts/demo-mock-lauf.sh`.

## Worker-Umgebung

- **`workdir`** bindet nicht nur den Prompt, sondern das tatsächliche
  Arbeitsverzeichnis des Agentenprozesses (`cwd`) und, über `_run_check`,
  auch jeden konfigurierten Prüfauftrag. Eine reine Pfadangabe im Prompt
  wäre keine technische Bindung.
- **`env`** (optional, Standard leer) überschreibt gezielt einzelne
  geerbte Umgebungsvariablen für Agententurn und Prüfaufträge, ohne die
  übrige geerbte Umgebung zu ersetzen. Das ist nötig, wenn eine vom
  Aufrufer geerbte `PYTHONPATH` sonst denselben Paketnamen aus einem
  fremden Quellstand (z. B. der eigenen ki-dev-Installation) statt aus
  `workdir` auflösen würde: `cwd` allein schützt bei einem `src/`-Layout
  nicht davor.
- **Prüfaufträge** bleiben Sache der Orchestrierung; der Worker prüft
  gezielte Entwicklungsfälle selbst, ohne die bekannte Umgebung neu
  suchen zu müssen.

Der `workdir` ist der isolierte Bau-/Review-Worktree. `target_workdir` ist ein
zweiter, sauberer Worktree desselben Git-Repositories, der auf `target_ref`
steht. Vor dem Start stehen beide auf demselben Basiscommit. Damit ist der
vollständige Lauf ohne Kopieren von Agentennachrichten startbar; Bau und Review
werden aus der Konfiguration in getrennten Sitzungen fortgesetzt.

Der Lauf liegt unter
`${XDG_STATE_HOME:-~/.local/state}/ki-dev/runs/<repo>/<run-id>/`:

| Datei | Inhalt |
| --- | --- |
| `record.json` | Datensatz: Lauf-Maschine, offene Operation, Ablaufzustand, Laufdaten |
| `manifest.json` | unveränderlicher Auftrag samt Konfiguration |
| einzelne JSON-Dateien | unveränderliche Operations- und Review-Nachweise |

- **Absicht vor Wirkung:** Vor jeder externen Wirkung speichert der
  Ausführer die Absicht (`started`), danach das Ergebnis. Endet der
  Prozess dazwischen, ist der Lauf `uncertain`, außer die Operation
  gehört zum wiederholbaren Abschlussweg.
- **Ein Schreiber:** Ein Lauf hat genau einen Schreiber; ein zweiter
  Aufruf für denselben Lauf wird abgewiesen.
- **Projektion:** Die an den Reviewer übergebene Projektion bleibt auch
  nach einem Neustart byte-, zeilen- und gesamtbegrenzt.

Bei `NEEDS_DECISION` und `ESCALATE` hält der Prozess dauerhaft an.

**Ausnahme:** Meldet der Worker `needs_decision` oder `escalate`, nachdem
er selbst Dateien geändert hat, geht die Runde wie ein Ergebnis durch
Nachweis, Test-Tor und Review. Das Review prüft den gemeldeten Grund
gegen Auftrag und Tests:

- `decision` hält für den Menschen an,
- `fix` schickt den Worker in die nächste Runde.

So hält ein behaupteter Widerspruch, den es nicht gibt, oder ein Aufgeben
bei rotem Test den Lauf nicht allein an. Ob der Worker etwas geändert
hat, ermittelt der Ausführer aus dem Arbeitsstand (Fakt `worker_changed`
in `implement.toml`).

Fortsetzen nach einem Halt:

```bash
bd update BEAD --acceptance "…"   # Entscheidung am Auftrag
ki-dev -f implement resume run-42 # oder mit --answer "…"
```

Wohin `resume` nach einer Eskalation führt:

- **Eskalation des Reviewers:** wieder zum Reviewer und niemals direkt zu
  `PASS`.
- **Eskalation des Workers** (`worker_escalate`): wieder zum Worker. Er
  erhält die Entscheidung im Auftrag. Danach folgen Prüfungen und Review
  wie nach jedem Bau-Turn.

Wenn ein externer Aufruf nachweislich begonnen wurde, aber kein
Ergebnisartefakt existiert, meldet der Lauf `uncertain`. Er wiederholt den
Aufruf nicht automatisch. Damit verspricht der Ausführer keine unbelegbare
Exactly-once-Ausführung über Agentenprozesse, Git und Beads hinweg.

Nach einem manuellen Abgleich kann das erwartete JSON-Ergebnis der
angezeigten `operation_id` ausdrücklich übernommen werden:

```bash
ki-dev -f implement resume run-42 --reconcile-result abgeglichen.json
```

Ohne diesen expliziten Abgleich bleibt der Lauf angehalten.

Für eine Bauoperation (`work`) nennt das Ergebnis neben `summary` auch
`event`: `worker_completed`, `worker_needs_decision` oder
`worker_escalate`. Ein Ergebnis ohne `event` wird abgewiesen und nicht als
erledigt übernommen. Das gilt auch für ein Ergebnis, das vor Einführung des
Worker-Halts gespeichert wurde.

```json
{"summary":"Funktion ergänzt, Tests grün","event":"worker_completed"}
```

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
 "answers":{"invalid_input":"...","fake_only":"...","open_notes":"..."},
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

## Verbrauchsschutz

Ein CLI-Aufruf kann viele interne Modellanfragen enthalten.
Deshalb gelten zusätzlich zu den Maschinenzählern folgende
konfigurierbare Standardgrenzen:

| Grenze | Standard | Wirkung |
| --- | ---: | --- |
| `safety_limits.max_agent_calls` | 6 | Bau und Review zusammen, inkl. fehlgeschlagener Aufrufe |
| `safety_limits.max_fresh_tokens` | 1.000.000 | Input, Cache-Schreiben und Output, ohne Cache-Lesen (das begrenzt die Kostengrenze); Prüfung vor dem nächsten Aufruf |
| `safety_limits.max_claude_cost_usd` | 3 | Summe der von Claude gemeldeten API-Kostenwerte |
| `safety_limits.max_failed_corrections` | 2 | Nach zwei abgelehnten Korrekturen seit Start oder letzter Entscheidung des Menschen kein weiterer automatischer Bau |
| `safety_limits.max_stagnant_changes` | 3 | Bei so vielen CHANGES in Folge an derselben `requirement_ref` (die aktuelle Runde eingeschlossen) kein weiterer automatischer Bau |
| `safety_limits.min_remaining_percent` | 10 | Zentrale, rollenunabhängige Schutzreserve des Fünfstundenkontingents (siehe unten); betrifft nicht `max_claude_cost_usd` (bezahlte Zusatznutzung) |
| `budget.max_usage_delta_percentage_points` je Rolle | 20 | Aufgaben-Delta-Budget des Fünfstundenkontingents (siehe unten) |
| `worker.budget.max_turns` / `review.budget.max_turns` | 12 | Native Claude-Turn-Grenze pro Aufruf |
| `budget.max_budget_usd` je Rolle | 1 | Native Claude-Kostengrenze pro Aufruf |
| `budget.max_context_tokens` je Rolle | 80.000 | Kontextvorprüfung durch die Orchestrierung vor jedem Bau-/Review-Aufruf und bei Resume (siehe unten) |
| `budget.timeout_s` je Rolle | 180 s | Prozesstimeout für beide Adapter; der kleinere Wert aus Rollen-Timeout und Budget gilt. Eine vorgeschaltete CLI-Versionsprobe teilt sich diese Frist mit dem Turn, statt sie zu verdoppeln (siehe [cli-adapters.md](cli-adapters.md#versionsprobe-teilt-sich-die-zeitgrenze-mit-dem-turn)) |

Beispiel für eine bewusst kleinere Schranke auf oberster Konfigurationsebene:

```json
"safety_limits": {
  "max_agent_calls": 4,
  "max_fresh_tokens": 500000,
  "max_claude_cost_usd": 2,
  "max_failed_corrections": 1,
  "min_remaining_percent": 10
}
```

Die Rolle kann ein `budget`-Objekt mit den fünf oben genannten Feldern
(inklusive `max_usage_delta_percentage_points`) enthalten. Nicht
angegebene Werte erhalten die Standardwerte; wirksame Rollenbudgets und
Laufgrenzen werden beim Start im Manifest gespeichert. `safety_limits`
ist ein vollständiger Satz: ein Altlauf, dessen gespeichertes Manifest
`min_remaining_percent` noch nicht enthält, startet nicht automatisch
neu (siehe `CallLedger.limits`).

**Zähler:** `max_agent_calls`, `max_fresh_tokens`, `max_claude_cost_usd`,
`max_failed_corrections` und `max_stagnant_changes` sind konservative
Betriebsvorgaben, keine aus dem Abo abgeleiteten Werte. Ein CLI-Aufruf
kann viele interne Modellanfragen enthalten, und diese Zähler bilden
weder das verbleibende Kontokontingent noch dessen Anteil ab. Ein
früherer Lauf hat trotz greifender Zähler das tatsächliche
Fünfstundenkontingent erreicht (`rate_limit`/HTTP 429/`five_hour`,
siehe [uar-2-02-verbrauch.md](ki-dev/uar-2-02-verbrauch.md)).

**Prozentgrößen:** `max_usage_delta_percentage_points` und
`min_remaining_percent` sind deshalb keine weiteren Tokenzähler, sondern
echte, vom Executor gemeldete Prozentgrößen des Kontokontingents; siehe
"Fünfstundenkontingent-Vorprüfung" unten.

**Herkunft:** Eine erste Fassung dieser Prüfung maß einen absoluten
Kontostand-Schwellenwert (`max_five_hour_used_percent`,
ki-dev-ablauf-hju). Das war inkonsistent mit jedem anderen Feld dieser
Tabelle (alle sind kumulative Budgets ab Laufstart, keine
Kontostand-Momentaufnahmen) und wurde durch das unten beschriebene
Delta-/Reserve-Paar ersetzt (ki-dev-ablauf-dqv).

### Executoren

Ein Executor ist Daten des Gerüsts
([`src/ki_dev/adapter/executors.toml`](../src/ki_dev/adapter/executors.toml)):
ein Name bindet einen Transport (Code je Anbieter) und deklariert die
Messungen, die der Ausführer verlangt. Das Profil wählt je Rolle nur
den Namen.

| Executor | Transport | `measures` |
| --- | --- | --- |
| `claude` | `claude-cli` | `context`, `quota`, `budget` |
| `codex` | `codex-cli` | `quota`, `budget` |
| `manual` | `console` | – |
| `inbox` | `inbox` | – |
| `mock` | `mock` | – |

Deklariert heißt Pflicht: fehlt der Messwert, hält der Lauf. Nicht
deklariert heißt, der Wächter gilt nicht -- ohne `budget` wird der
Aufruf weder reserviert noch gezählt noch gebucht. Beim Laden prüft
`adapter/registry.py` (JSON Schema, dann benannte Prüfung), dass
`measures` nur enthält, was der Transport kann:

```
[executor.manual] transport = "console", measures = ["quota"]
→ executor.manual.measures: Transport console misst kein quota
```

### Kontextvorprüfung

Vor jedem Bau-/Review-Aufruf eines Executors mit `context` und bei
Resume misst der zuständige Adapter
(`Executor.measure_context(session_id)`) den zuletzt bekannten
Sitzungskontext; **Freigabe, Halt und Persistenz entscheidet
ausschließlich die Orchestrierung** (`flow_ops.implement.runtime._context_guard`),
nie eine Selbsteinschätzung des Agenten oder eine Prompt-Anweisung.
Ein Adapter liefert nur den Messwert.

Der Messwert trägt eine von drei Herkunftsarten (`ContextStatus`):

| Herkunft | Bedeutung | Wirkung |
| --- | --- | --- |
| `measured` | echter Messwert vorhanden | `>= max_context_tokens` hält vor dem Aufruf an |
| `unsupported` | der Transport bietet keine Messung, obwohl der Executor `context` deklariert | hält vor dem Aufruf an |
| `unavailable` | Messung vorgesehen, aber gerade nicht lesbar (fehlende/mehrdeutige lokale Ablage einer genannten Sitzung) | hält vor dem Aufruf an -- ein unbelegter Kontext gilt nicht als klein |

Eine Sitzung, die erst der Aufruf anlegt (ohne `session_id`), hat noch
keinen Kontext; für sie misst der Wächter nichts.

Eine erreichte oder unbelegte Grenze führt vor dem nächsten externen
Aufruf zur Pause:

- **Meldung:** Sie nennt Rolle, Executor, Sitzung, Messwert (falls
  vorhanden), Grenze und Herkunft; es entsteht eine Handoff-Datei wie bei
  jeder anderen Eskalation.
- **Kleiner Kontext ohne weiteren Blocker:** Dieselbe Sitzung läuft
  unverändert weiter.
- **Anderer Pausegrund** (z. B. `NEEDS_DECISION`): Er kann trotz kleinem
  Kontext ein Handoff erzeugen.
- **Kein Sitzungswechsel:** Keiner der beiden Fälle erzwingt ihn, und
  automatische Sitzungsrotation ist nicht Teil dieses Mechanismus (siehe
  "Kompakte Sitzungsübergabe" oben).
- **Resume:** prüft den dann aktuellen Messwert erneut, nicht den
  ursprünglichen.

### Fünfstundenkontingent-Vorprüfung

Geplanter Ausbau (2026-09-17):
[Tokenmessung und Estimatoren](architecture/tokenmessung-estimatoren.de.md)
beschreibt normalisierte Verbrauchsbilanzen, Mehrmodell-Schnittprüfung und
kalibrierte Prognosen. Diese Erweiterungen sind noch kein Runtime-Verhalten.
Vor dem nächsten echten Laufnachweis ist zusätzlich der manuelle Messabgleich
`ki-dev-ablauf-wu0.1` erforderlich; er blockiert in Beads `ki-dev-ablauf-uar.2`.
Die nachfolgend beschriebenen bestehenden Guards bleiben unabhängig davon
wirksam.

Vor jedem Bau-/Review-Aufruf eines Executors mit `quota` und bei
Resume misst der zuständige Adapter
(`Executor.measure_quota(session_id)`) den zuletzt bekannten
Verbrauchsanteil des rollierenden Fünfstundenfensters des
Kontokontingents; **Freigabe, Halt und Persistenz entscheidet
ausschließlich die Orchestrierung** (`flow_ops.implement.runtime._quota_guard`),
nie eine Selbsteinschätzung des Agenten. Ein Adapter liefert nur den
Messwert.

Zwei unabhängige, gemeinsam ausgegebene Pausengründe (keine
Kurzschluss-Auswertung -- eine erreichte Grenze verdeckt nicht, dass
auch die andere greift, `flow_ops.implement.runtime._call_guards`):

1. **Aufgaben-Delta-Budget** (`budget.max_usage_delta_percentage_points`,
   je Rolle): wie viele Prozentpunkte das beobachtete, kontoweite
   Kontingent seit der Basislinie dieser Rolle im aktuellen
   Fünfstundenfenster gewachsen ist. Ein konservatives Pausesignal,
   keine exakte Zurechnung -- paralleler Verbrauch derselben Rolle
   *und* anderer Sitzungen desselben Kontos zählt mit (das
   Kontingent ist kontoweit, siehe unten).
2. **Zentrale Schutzreserve** (`safety_limits.min_remaining_percent`):
   hält an, sobald für diese Rolle kaum noch Kontingent übrig ist,
   unabhängig vom Aufgabenbudget.

Beides ist eine Pause-Schwelle vor dem nächsten Aufruf, keine harte
Echtzeitgrenze: ein einzelner Aufruf kann sie überschreiten, da er
nicht unterbrochen werden kann.

Anders als bei der Kontextvorprüfung gibt es hier keinen Status, der
einen Aufruf freigibt, außer einem tatsächlichen Messwert -- für ein
Kontokontingent gibt es keine sichere Annahme "kein Nachweis = ok":

| Herkunft (`QuotaStatus`) | Bedeutung | Wirkung |
| --- | --- | --- |
| `measured` | echter, vom Executor gemeldeter Prozentwert | Delta- und Reserve-Prüfung wie oben |
| `pending` | der Adapter misst erst mit der Antwort und hat noch keinen aktuellen Wert (neue Sitzung, `claude-cli` vor dem ersten Turn oder nach Fensterwechsel, `codex-cli` ohne aktuellen Kontowert; siehe [cli-adapters.md](cli-adapters.md)) | lässt den Aufruf zu; Reserve und Delta greifen ab dem nächsten |
| `unsupported` | dieser Adapter liefert keinen verbrauchsfreien, nicht-interaktiven Nachweis | hält an, als eigene Ursache "Messwert fehlt" gemeldet |
| `unavailable` | Messung vorgesehen, aber gerade nicht lesbar (z. B. Codex-Rollout fehlt/mehrdeutig, oder die Sitzung hat seit dem letzten Messwert ohne Messwert geantwortet) | hält an, ebenfalls als "Messwert fehlt" gemeldet, nie vermischt mit "Budget/Reserve erreicht" |

`codex-cli` liest dazu verbrauchsfrei die lokale Rollout-Ablage unter
`~/.codex/sessions/JJJJ/MM/TT/rollout-*-<session_id>.jsonl` und nimmt
das `token_count`-Ereignis mit dem 5h-Fenster (`window_minutes == 300`)
im Kontingent-Topf des Kontos (`limit_id` `codex`).

Das Kontingent ist **kontoweit, nicht sitzungsgebunden**: Die eigene
Sitzung einer Rolle kann länger nicht mit der API gesprochen haben,
während eine andere Sitzung desselben Kontos es zwischenzeitlich
weiter verbraucht hat. Ein noch nicht abgelaufenes Fenster beweist
keinen aktuellen Kontostand. Daraus folgt für die Messung:

- **Quelle:** das zeitlich jüngste `token_count`-Ereignis über ALLE
  lokalen Rollouts, nicht nur die der eigenen Sitzung. `session_id`
  bleibt eine Gültigkeitsprüfung, nicht die Messquelle
  (`codex_quota.codex_quota`).
- **Suche:** Sie liest jede Rollout-Datei vollständig, ohne Frühabbruch
  nach Datei-Änderungszeit. Eine Beziehung zwischen der Änderungszeit
  einer Datei und dem Ereignis-Zeitstempel in ihrem Inhalt ist technisch
  nicht garantiert (Kopien, Wiederherstellung, verzögertes Schreiben)
  und trägt deshalb keine Suchbegrenzung, solange eine solche Beziehung
  nicht nachweisbar gilt.
- **Vergleich:** zwischen Dateien wie innerhalb einer Datei über geparste
  Zeitwerte. Die Zeitstempel-Strings selbst taugen nicht
  (unterschiedliche Nachkommastellen-Länge sortiert als Text falsch,
  `...:00Z` nach `...:00.500Z`, obwohl Ersteres früher ist), ebenso wenig
  die physische Zeilenreihenfolge (eine chronologisch sortierte
  Zeilenfolge innerhalb einer Rollout-Datei ist technisch nicht
  garantiert).

Drei zusätzliche Bedingungen, bevor ein Messwert als Nachweis gilt:

1. **Fenster nicht zurückgesetzt:** Ein Messwert, dessen Fenster laut
   `resets_at` bereits zurückgesetzt ist, gilt nicht als `0`, sondern als
   `unavailable`.
2. **Zeitstempel plausibel:** Ein Messwert mit einem Ereignis-Zeitstempel
   merklich nach der aktuellen Zeit (jenseits einer kleinen Uhrtoleranz,
   `CLOCK_SKEW_TOLERANCE_S`) gilt als unplausibel, nicht als "besonders
   frisch".
3. **Hinreichend aktuell:** Ein Messwert gilt nur bis
   `MAX_MEASUREMENT_AGE_S` (Standard 1800 s) nach seinem eigenen
   Ereignis-Zeitstempel als hinreichend aktuell. Ein noch nicht
   abgelaufenes Fenster allein beweist keine Aktualität; ein Messwert
   kann Stunden alt und trotzdem technisch "im Fenster" sein.

Diese Altersschwelle begrenzt Unsicherheit, garantiert aber keinen
tatsächlich aktuellen Kontostand; ohne live abfragbaren Kontostand ist
mehr lokal nicht beweisbar.

**Betriebsvoraussetzung:** Die Kontozuordnung der durchsuchten lokalen
Ablage (`CODEX_HOME` bildet durchgehend genau ein Konto ab) ist
dokumentiert, aber technisch nicht prüfbar: Weder `session_meta` noch
`rate_limits` tragen ein Kontomerkmal. Die Altersschwelle mindert dieses
Risiko zusätzlich, da nur kürzlich aktive Daten überhaupt als Nachweis
akzeptiert werden.

Die Basislinie für das Delta-Budget ist rollengebunden, liegt unter
`<run>/quota/<rolle>.json` und überlebt Resume unverändert
(`runner.safety.QuotaBaseline`). Wie sie auf ein verändertes `resets_at`
reagiert:

| `resets_at` gegenüber der Basislinie | Folge |
| --- | --- |
| steigt (echter Fensterrollover) | Basislinie bewusst neu auf `0`: Das Kontingent hat sich real erneuert, ein neues Budget pro Fenster ist beabsichtigt, kein kumulatives Aufgabenbudget über Fenstergrenzen hinweg. |
| geht zurück | Kein legitimer neuer Fensterstand, sondern ein widersprüchlicher Messwert; wird als eigener Pausengrund gemeldet, nicht als stiller Reset übernommen. |
| weicht bis 60 Sekunden ab, in beiden Richtungen | Dasselbe Fenster: Codex meldet dasselbe Fensterende um Sekunden versetzt. Die Basislinie folgt, das Delta zählt weiter. |

`claude-cli` hat keinen Messweg vor einem Aufruf: Claude Code liefert
den 5h-Anteil verbrauchsfrei nur mit einer Antwort (`rate_limit_event`
in `stream-json --verbose`). Der Adapter legt ihn nach jedem Turn ab
und meldet vor dem ersten Turn `pending`.

**Der erste Aufruf einer Sitzung ist darum ungemessen** und nur durch den
reaktiven Halt (`rate_limit`/HTTP 429) geschützt; die Delta-Basislinie
entsteht mit dem Wert nach diesem Aufruf.

`calls/` enthält unveränderliche Start- und Ergebnisbelege mit
Verbrauch, Dauer und Fehlergrund. Die Reservierung vor einem Aufruf
wird gesperrt gegen gleichzeitige Reservierungen; ein Neustart setzt
keinen Zähler zurück. Die Bilanz zählt Cache-Lesetokens mit und
vermeidet bei Codex deren Doppelzählung als ungecachten Input.

Ein Agentenfehler, verweigerte Berechtigung, Kontingentabbruch, fehlender
Verbrauchsnachweis oder eine erreichte Grenze führt zu einer
Maschineneskalation `execution_guard` und zum Halt `paused_interactive`
(Lauf; der Ablauf bleibt stehen) mit Übergabe. Es folgt kein automatischer Agenten-Retry.
Das gilt auch für unbekannte CLI-Fehler; sie gelten nicht ohne Nachweis
als vorübergehend. Fachliche Review-Nachrichten bleiben davon getrennt.

## Kompakte Sitzungsübergabe statt unbegrenztem Resume

Je Rolle gibt es eine Sitzung: genannt im Profil oder beim ersten Aufruf
von ki-dev angelegt (siehe Profil oben). ki-dev rotiert sie nicht
selbst; das wäre ein eigenständiger Mechanismus, den dieses Design
nicht vorsieht.

Stattdessen schreibt jede Pause (`paused_interactive`) und jeder Halt in
`waiting_decision` unter `<run>/handoff/` eine kompakte, auftragsgebundene
Übergabe. Anlässe sind Verbrauchsgrenze, Kontextvorprüfung, Stillstand,
Agentenfehler, erschöpfte Protokoll-/Prozessversuche und das
Reviewer-Urteil `ESCALATE`/`NEEDS_DECISION`. Die Übergabe enthält:

- Auftrag und Abnahmekriterien,
- maßgebliche Quellen,
- die noch offene bzw. bereits abgelöste `requirement_ref`,
- die bisher verworfenen Korrekturversuche (Runde, Referenz, Begründung;
  kein Bau-/Review-Transkript),
- den bisher belegten Verbrauch.

Ein Mensch entnimmt der jüngsten Datei genau das, was eine frisch
vorbereitete Rollensitzung braucht, statt den wachsenden Sitzungsverlauf
per `--resume` unbegrenzt fortzusetzen. Rollentrennung, Provenienz und die
bestehende Verbrauchsbilanz bleiben dabei erhalten; ein Sitzungswechsel
ist kein Budgetreset (siehe "Eskalation bei Stillstand").

## Eskalation bei Stillstand

Fortschritt heißt: eine andere oder gelöste `requirement_ref` (siehe
"Auftragsbindung für CHANGES"), nicht mehr Diff-Zeilen, mehr grüne
Tests oder dieselbe geänderte Datei.

- **Halt:** Bindet der Reviewer `max_stagnant_changes` CHANGES in Folge an
  dieselbe Referenz, hält der Lauf vor dem nächsten Bauaufruf an,
  unabhängig davon, ob jeder einzelne Befund für sich reparierbar wirkt.
- **Meldung:** Sie nennt Referenz, Anzahl der Wiederholungen und den bisher
  aus `calls/` belegten Verbrauch.
- **Zählung:** Die Serie wird bei jeder Prüfung aus den persistierten
  Review-Nachrichten neu berechnet; ein Neustart, Sitzungswechsel oder
  eine Antwort setzt sie nicht zurück.
- **Nach der Klärung** (`ki-dev -f implement resume --answer ...`): Derselbe
  Reviewer prüft dieselbe Runde erneut, statt automatisch denselben
  unveränderten Reparaturansatz erneut zu bauen; Verbrauchsgrenzen bleiben
  dabei wirksam.

Eine Wiederaufnahme braucht eine ausdrückliche Antwort. Sie hebt
Verbrauchsgrenzen nicht auf. Ein begonnenes, nicht bilanziertes Ergebnis
bleibt ungeklärt.

Beim Abgleich einer solchen `uncertain`-Operation muss
`--reconcile-result` neben dem fachlichen Artefakt auch `usage` enthalten:

- `input_tokens`, `output_tokens`, `cache_read_input_tokens` und
  `cache_creation_input_tokens`,
- bei Claude zusätzlich `cost_usd`.

Werte müssen aus dem tatsächlichen Aufruf stammen. Altläufe ohne Bilanz
erhalten keinen automatischen neuen Agentenaufruf. Ein textuelles „weiter“
ersetzt weder diesen Nachweis noch eine Neuplanung mit kleinerem Auftrag
und vorbereiteter frischer Sitzung.

Was die laufbezogene Bilanz abdeckt:

- **Schrittgrenzen:** Die Lauf-Token-/Kostensumme wird an
  CLI-Schrittgrenzen geprüft und kann durch den gerade laufenden Aufruf
  überschritten werden.
- **Claude:** hat zusätzlich die nativen Grenzen innerhalb dieses Aufrufs;
  auch diese sind keine Reservierung eines exakten Aboanteils.
- **Codex:** Hier werden keine nativen Turn-/USD-Grenzen behauptet. Seine
  Aufrufe werden zeitlich begrenzt und anschließend bilanziert.
- **Nicht Teil der Bilanz:** andere Läufe oder manuelle Sitzungen desselben
  Kontos.

Der konkrete Anlass und die Messmethode stehen in der
[Verbrauchsanalyse zu uar-2-02](ki-dev/uar-2-02-verbrauch.md).

## Geprüfter Abschluss

`PASS` ist noch kein Erfolg. Der Abschluss läuft in vier Schritten:

1. Der Ausführer bindet `PASS` an den exakten, zuletzt geprüften Commit
   sowie dessen Baum-ID.
2. Er erzeugt einen kompakten Commit mit dem Laufbasiscommit als Parent und
   exakt demselben Baum.
3. Er führt im Ziel-Worktree `git merge --ff-only` aus, aber nur, wenn
   Quell- und Zielarbeitsbaum sauber sind, der geprüfte Commit noch
   unverändert ist, der Zielbranch noch auf der Laufbasis steht und beide
   Baum-IDs identisch sind.
4. Erst die erneute Prüfung des integrierten Commit und Baums ergibt
   `passed` / `PASSED`.

Alle vier Abschlussoperationen besitzen unveränderliche Artefakte. Nach einem
Prozessabbruch genügt daher:

```bash
ki-dev -f implement resume run-42
```

Eine bereits nachgewiesene Integration wird dabei nicht wiederholt. Ein
negatives Drift-Gate pausiert; nachdem die äußere Ursache behoben wurde, wird
dieselbe Phase mit einer gebundenen Bedienerantwort erneut geprüft:

```bash
ki-dev -f implement resume run-42 --answer "Zielstand extern geprüft und korrigiert"
```

### Autorenidentität des integrierten Commits

Autor und Committer sind die Identität des Zielrepos (`git config
user.name`/`user.email` oder `GIT_AUTHOR_*`), eingefroren beim Start der
Finalisierung. Der Start (vor dem ersten Agentenaufruf) und das Einfrieren
weisen zurück: leere Werte, `=` als Name oder E-Mail, E-Mail ohne `@` sowie
die Platzhalter `ki-dev@example.invalid` und `agent@ki-dev-ablauf.invalid`.
Die Meldung nennt die Abhilfe (`git config user.name "Vorname Name"`,
`git config user.email …` oder `GIT_AUTHOR_*` setzen). Testadressen wie
`test@example.invalid` bleiben gültig. Vor `commit-tree` wird die
eingefrorene Identität erneut geprüft; ein Altlauf mit eingefrorenem `=`
hält dort an, ohne Commit und ohne Änderung des Ziel-Refs. Ki-dev
schreibt keine Git-Konfiguration und codiert keine Identität.

Befund zur Ursache von `= <=>` (ki-dev-ablauf-uqib): `git config user.name
= "Vorname Name"` setzt `user.name` auf `=`; der eigentliche Wert wird als
value-pattern gelesen und bleibt wirkungslos (belegt in einem Wegwerf-Repo,
Exitcode 0). Ebenso `git config user.email = ADRESSE`. Im Repo gibt es
keinen Aufruf, der so schreibt: `git config`-Aufrufe in `src/`, `scripts/`,
`readme-scripts/`, `Makefile`, `docker/` setzen nur `ki-dev.beadsJournal`
und im Journal-Repo die gelesene Identität
(`beads_journal/journal.py`); `docker/agent/entrypoint.sh` setzt nur Dolt-
Werte. Die Herkunft des fehlerhaften Aufrufs ist deshalb ein manueller
oder externer Aufruf, nicht belegt. `ki-dev@example.invalid` stammt aus
`GIT_AUTHOR_EMAIL`/`GIT_COMMITTER_EMAIL` in `finalize_history` (Commit
a67cb6e), entfernt in b981025 zugunsten der Zielidentität;
`agent@ki-dev-ablauf.invalid` ist der Dolt-Standard in `compose.yaml` und
`docker/agent/entrypoint.sh`.

## Git- und Beads-/Dolt-Grenze

Ein Git-Worktree isoliert nur Git-Dateistand und Branch, nicht automatisch die
von `bd` verwendete Dolt-Datenbank. Der kleine Go-live-Schnitt unterstützt
deshalb ausschließlich `data_mode: "file_proposal"`:

- **Erlaubt:** Der Agent darf einen dateibasierten Änderungsvorschlag
  erzeugen.
- **Unverändert:** Die Beads-/Dolt-Referenz muss von der Laufbasis bis über
  die Integration unverändert bleiben, außer der Mensch bestätigt den Stand
  (`--accept-beads`). Weicht sie beim Einfrieren ab, hält der Lauf mit
  `finalization_refused` an.
- **Abgewiesen:** Direkte Beads-Schreibwirkungen von Agenten oder
  `data_mode: "beads_direct"`. Sie dürfen erst unterstützt werden, wenn ein
  eigener isolierter, versionierter DB-Arbeitsstand samt geprüftem Delta und
  kontrollierter Übernahme vorhanden ist.

`.beads/issues.jsonl` ist dabei nur Export, nie DB-Wahrheit.

## Begrenzte Review-Projektion

`project_review_context` (`review_context.py`) begrenzt, was der Reviewer je
Runde tatsächlich sieht -- `projection_limits` (siehe oben) je Datei und
insgesamt, unabhängig davon, wie groß Delta oder Laufhistorie wirklich sind:

- Laufzeit-/Cache-/interne Dolt-Pfade (`.ki-dev`, `.beads/*` außer
  `issues.jsonl`, `.venv`, `__pycache__`, `.pytest_cache`, `.ruff_cache`,
  `.hypothesis`, `.loope`) werden nie als Diff-Inhalt übergeben, beliebig
  tief verschachtelt.
- Binärdateien erscheinen nur als Pfad, Änderungsart und Git-Blob-Referenz
  (`index=<a>..<b>` aus dem Diff, falls vorhanden), nie als Binärpatch/Base64.
- Generierte Lockfiles (`package-lock.json`, `yarn.lock`, `poetry.lock`,
  `Cargo.lock`, `go.sum`, ...) erscheinen zunächst nur als Zeilen-Statistik;
  volle Details kommen ausschließlich per gezieltem Nachladen
  (`preferred_paths`, s. u.).
- Jede Auslassung (Laufzeitpfad, Binärinhalt, Lockfile-Zusammenfassung,
  Zeilen-/Byte-/Gesamtgrenze) wird als `OMITTED [<referenz>] reason=<grund>`
  festgehalten; die Projektion behauptet nie stillschweigend Vollständigkeit.
- Auch ein einzelner, sehr großer JSON-Einzeiler fällt unter die
  Byte-Grenze je Datei, unabhängig von der Zeilenzahl.

`preferred_paths` ist der einzige Nachlademechanismus:

- Nur Pfade des aktuellen Schrittdeltas sind zulässig.
- Sie werden zuerst einsortiert und umgehen für Lockfiles die
  Zusammenfassung, ohne Datei- oder Gesamtgrenzen zu lockern.

Ein abschließender Review sieht sowohl den Schrittdelta als auch den
kumulierten Laufdelta seit Laufbeginn. Reicht der Nachweis wegen
Begrenzung nicht aus, ist gezieltes Nachladen oder ein Stopp angezeigt,
kein unbegründetes PASS.
