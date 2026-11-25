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
[Git und Beads](#git--und-beads-dolt-grenze)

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

`implement.toml` bindet über `ops = "ki_dev.runner.cli"` die Befehle
`start`, `resume`, `status` und `history` des gemeinsamen Ausführers.
Der Einstieg verbindet den gewählten Ablauf mit den Paket-Ops und
dem Ausführer in `ki_dev.runner.package`.

Aus dem Bead ([Pflichtfelder](antworten.de.md#pflichtfelder-je-zustand)):
Titel, Beschreibung, Design und die Übersicht der Eltern-Epics werden
`task`, `acceptance_criteria` (nummeriert `1.`, `2.` …) werden `AC1`,
`AC2` …, `sources` ist `bd:BEAD` plus `metadata.handoff.source_refs`.

Hält `start` oder `resume` vor dem ersten Agentenaufruf, weil die
Bead-Eingabe ungültig ist, endet der Aufruf mit Exit 2: fehlende, leere
oder ungültige Felder, Form der Abnahmekriterien, Befehl ohne
`[[tests]]`-Eintrag oder fehlendes `[recheck]`. Ist der Lauf angelegt,
nennt die Ausgabe `status` `stopped` und unter `reason` die Ursache;
lehnt `start` den Bead schon vorher ab, steht nur die Meldung auf
stderr. Andere Ergebnisse behalten ihren Exit-Code.

Das Profil (TOML) enthält alles andere; Auftragsfelder darin sind ein
Fehler:

```toml
workdir = "/absoluter/pfad/zum/repository"
access_profile = "write" # Obergrenze: kann Rollenrechte nur einschränken

[finalization]
target_workdir = "/absoluter/pfad/zum/sauberen-ziel-worktree"
target_ref = "refs/heads/main"
commit_message = "Geprüfter Abschluss (projekt-42)"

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

[limits]                 # Lauf: Verbrauch und Wiederholungen
max_agent_calls = 6
protocol_attempts = 3
process_retries = 3

[flow_limits]            # Ablauf: Runden
changes_rounds = 5

# Beispiel für ein Paket mit eigener Operation score
# [params.score]
# threshold = 0.87
```

`[params.NAME]` überschreibt einzelne Startwerte aus der Bindung
`[op.NAME]` einer Paketfunktion. Operation und Schlüssel müssen im Ablauf
deklariert sein, und der Wert muss zum Typ des Startwerts passen. Die
Parameter stehen beim Start fest. `resume` verwendet die
gespeicherten Werte auch nach einer Änderung der Profildatei.
`resume --profile` weist abweichende Parameter zurück. `status`
zeigt die beim Start gesetzten Profilwerte unter `params` je Operation.
[Beispiel für Paket und Profil](ablaufpakete.de.md#paket-mit-eigener-operation).

Weist ki-dev eine Antwort als Vertragsfehler ab, wiederholt der Ablauf
die Operation (`protocol_attempts`, laufweit); die Wiederholung nennt der
Rolle den Fehler in der Zeile „Vertragsfehler deiner vorigen Antwort“,
bei unlesbarem JSON mit Art und Stelle. Steht die Antwort in genau einem
umschließenden Markdown-Codeblock (```` ```json ````), fällt nur diese
Hülle weg; Text davor oder danach bleibt ein Vertragsfehler.

Ein `[[tests]]`-Eintrag mit `stage = "final"` läuft nicht in jeder Runde,
sondern erst im Schlussvorlauf nach einem Review-PASS (Vorgabe
`stage = "round"`: in jedem Vorlauf); bis dahin nennt der Bericht ihn als
zurückgestellt, und ein roter Schlussvorlauf geht an den Umsetzer zurück.

`session_id` ist optional:

- **Ohne `session_id`** legt ki-dev für die Rolle beim ersten Aufruf eine
  neue Sitzung an und setzt sie in den weiteren Runden fort, auch nach
  `resume` (abgelegt unter `<run>/sessions/<rolle>.json`).
- **Mit `session = "fresh"`** an der Turn-Operation eines Zustands
  ([Ablaufpakete](ablaufpakete.de.md)) beginnt jeder Aufruf dieses
  Zustands eine neue Sitzung, auch wenn das Profil eine `session_id`
  nennt (abgelegt unter `<run>/sessions/calls/<rolle>/<operation>.json`).
  Wiederholungen und `resume` desselben Aufrufs setzen sie fort. Die
  Sitzung der Rolle für andere Zustände bleibt unberührt.
  Kontextmessung und `max_context_tokens` gelten je Sitzung. Das
  Kontingent wird vor einem frischen Aufruf an der zuletzt angelegten
  Sitzung der Rolle gemessen (sonst an der Rollen-Sitzung).
- **Mit `session_id`** setzt ki-dev eine bestehende Sitzung fort; `worker`
  und `review` brauchen dann verschiedene.

Optionale Felder dürfen entfallen; für Grenzen gelten dann die
eingebauten Werte. Geprüft wird das Profil per JSON Schema
([`runner/profile.py`](../src/ki_dev/runner/profile.py)); die
Felder einer Rolle folgen aus dem Transport ihres Executors (siehe
[Executoren](#executoren)). Fehler nennen den Feldpfad, nie den Wert:

```
Profil .ki-dev/profiles/default.toml: worker: fehlende Felder ['model']
```

Der Ablauf definiert die Rechte unter `[roles.NAME]`: `beads` steuert den
Beads-Zugriff, `worktree` den Dateizugriff. In `implement` hat `worker`
`worktree = "write"`, `review` hat `worktree = "read"`; beide lesen Beads.
Das Profil besetzt die Rollen mit Executoren. Sein `access_profile` kann
den Dateizugriff einschränken: `read` begrenzt auch eine schreibende
Rolle auf Lesen, `write` erweitert keine Rollenrechte. `host` gibt
schreibenden Rollen eine volle Shell auf dem Host (siehe unten);
lesende Rollen bleiben bei `read`. Die Adapter
übersetzen die wirksamen Rechte in die Rechte ihrer CLI
([cli-adapters.md](cli-adapters.md)). Der optionale Rollenzweck `purpose`
ordnet Verbrauch zu (`implementation` als Standard oder `review`);
er erteilt keine Rechte.

`access_profile = "host"` ist für Abläufe gedacht, deren Agent selbst
`ki-dev`, `bd` und `git` bedient. Schreibende Rollen laufen dann mit
`--permission-mode bypassPermissions` (Claude) bzw. der Sandbox
`danger-full-access` (Codex). **Risiko:** Kein Container schützt den
Host; der Agent kann ohne Rückfrage alles, was der aufrufende Benutzer
darf, auch außerhalb des Arbeitsverzeichnisses. Der Wert gilt nur,
wenn er ausdrücklich im Profil steht, und ist nur ohne `[container]`
zulässig; mit `[container]` scheitert das Laden des Profils.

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

`references = ["/pfad/belege", "/pfad/protokolle"]` unter `[container]`
bindet jeden Ordner mit `--mount-ro` schreibgeschützt unter
`/references/<Ordnername>` ein, auch bei der Sichtbarkeitsprüfung.
Nur ausdrücklich genannte Ordner werden zusätzlich eingebunden.
`~` wird erweitert; relative Pfade beziehen sich auf das Arbeitsverzeichnis
beim Laden des Profils. Fehlende Pfade und Dateien weisen den Start ab.
Der Arbeitsordner bleibt separat eingebunden; Untersuchungsrollen lesen
ihn gemäß ihrem Auftrag nur ([Untersuchungsablauf](ablauf-investigate.de.md)).

Der Arbeitsordner muss in den Docker-Dateifreigaben liegen
(Docker Desktop: Einstellungen → Resources → File sharing).
Vor dem ersten Prozessaufruf je Pfad prüft ki-dev mit einer
temporären Markerdatei die Sichtbarkeit im Container. Fehlt sie,
endet der Aufruf mit `START_ERROR` und „Arbeitsordner <pfad> ist
im Container nicht sichtbar (Docker-Dateifreigaben prüfen)“;
Versionsprobe und Agent starten dann nicht.

Container-Live-Tests legen ihre Wegwerfprojekte unter
`KI_DEV_LIVE_TMP` ab, sonst unter `<repo>/.local/var/live-tmp`.
Dieser Ordner muss ebenfalls für Docker freigegeben sein. Jeder
Test erhält einen eigenen Unterordner und räumt ihn danach auf.
Die übrigen Live-Tests verwenden weiterhin das pytest-Tempverzeichnis.

## Adapter je Rolle

| `executor` | Felder | Halt |
| --- | --- | --- |
| `claude`, `codex` | `session_id`, `model`, `effort`, optional `timeout_s`, `budget` | Schutzhalt (`execution_stopped`) bei Kontext-/Kontingentgrenze |
| `openai-http` | `base_url`, `model`, optional `timeout_s`, `max_tokens`, `temperature` | Fehlerergebnis, wenn der Modellserver nicht antwortet ([lokales Modell](ausfuehrer-schutz.de.md#lokales-modell-openai-http)) |
| `manual` | – | Eingabe auf stdout, formale Antwort von stdin (Ende mit Strg-D); leere Antwort → `awaiting_input`, danach `ki-dev -f implement resume RUN_ID` |
| `inbox` | – | Eingabe in `<runs>/<RUN_ID>/inbox/*.input.md` → `awaiting_input`; Antwort als `*.answer.md` daneben legen, dann `resume` |
| `mock` | `answers`, optional `file` | Prozessfehler bei Listenende |

`--adapter [ROLLE=]NAME` ersetzt den Executor einer Rolle (`worker`,
`review`) oder beider durch einen Executor ohne Sitzungsangaben
(`manual`, `inbox`, `mock`); `claude` und `codex` brauchen Sitzung und
Modell und stehen deshalb im Profil.

- **Beim Start** gilt der Ersatz für den Lauf.
- **Bei `resume`** gilt er nur für diesen Aufruf: Das Manifest bleibt, die
  genommene Kante nennt den Ersatz im Feld `adapter` von `events.jsonl`.

```bash
ki-dev -f implement resume RUN_ID --adapter review=manual   # Review einmal von Hand
```

Der Mensch als Bote ist damit für diesen Ablauf nur ein Adapter.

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

Im neuen Review-Muster meldet der Schreibagent eine fehlende Voraussetzung
oder einen Widerspruch zwischen Auftrag und Code mit
`{"event": "blocked", "feedback": "…"}`. Schreiben und Korrektur halten
sofort in `P.blocked` (`awaiting_input`), auch nach Dateiänderungen.
Vorlauf und Review werden nicht aufgerufen. Die Entscheidung erfolgt über
den bestehenden Antwortmechanismus (`answer`/`--answer`); der Ablauf legt
keine eigene Rolle für den Antwortenden fest. `accept` beendet den Lauf
ohne Integration, `correct` führt zum Schreibzustand zurück. Die
Entscheidung steht im Bead. Neue Quellen werden nach `accept` außerhalb
dieses Laufs geklärt; `source` steht am Blockadehalt nicht zur Auswahl.

Fortsetzen nach einem Halt:

```bash
bd update BEAD --acceptance "…"   # Entscheidung am Auftrag
ki-dev -f implement resume run-42 # oder mit --answer "…"
```

Weicht der Beads-Stand beim Freeze von der Laufbasis oder vom
Review-Stand ab, bleibt der Lauf mit `stopped` am Freeze stehen.
Die Meldung nennt den aktuellen Hash. Mit
`ki-dev -f implement resume RUN --accept-beads HASH` bestätigst du
genau diesen Stand und setzt die Finalisierung fort. Änderungen
außerhalb des Lauf-Beads benötigen kein neues Review. Wurde das
Lauf-Bead selbst geändert, folgen erneut Vorlauf und Review mit dem
aktuellen Auftrag. Ohne Bestätigung oder mit einem anderen Hash
bleibt der Lauf unverändert angehalten.

Mit `resume RUN --preflight-args 'NAME=ARGS'` ergänzt du
Prüfargumente; `--preflight-skip 'NAME=GRUND'` lässt eine Prüfung
begründet aus. Beide Optionen sind wiederholbar und gelten für diese
Fortsetzung. Die Angaben werden im Laufdatensatz festgehalten.
Ohne Optionen läuft der Vorlauf vollständig wie bisher. Teilläufe
erlauben keinen PASS; der Bericht nennt Ergänzungen und Auslassungen.
Ein im Review angezeigter `control`-Vorschlag wird durch diese Optionen
vom Menschen übernommen.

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


## Weitere Kapitel

- [Aufträge und Status](ausfuehrer-auftraege.de.md)
- [Verbrauchsschutz](ausfuehrer-schutz.de.md)
- [Sitzungen und Abschluss](ausfuehrer-abschluss.de.md)

### Auftragsbindung für CHANGES

[Weiterlesen](ausfuehrer-auftraege.de.md#auftragsbindung-für-changes)

### Prüffragen und Beobachtungen

[Weiterlesen](ausfuehrer-auftraege.de.md#prüffragen-und-beobachtungen)

### Form der Abnahmekriterien

[Weiterlesen](ausfuehrer-auftraege.de.md#form-der-abnahmekriterien)

### Notizen des Beads

[Weiterlesen](ausfuehrer-auftraege.de.md#notizen-des-beads)

### Statusabfrage ohne Fortschreiben

[Weiterlesen](ausfuehrer-auftraege.de.md#statusabfrage-ohne-fortschreiben)

### Ereignisprotokoll je Übergang

[Weiterlesen](ausfuehrer-auftraege.de.md#ereignisprotokoll-je-übergang)

### Verbrauchsschutz
[Weiterlesen](ausfuehrer-schutz.de.md#verbrauchsschutz)

### Executoren
[Weiterlesen](ausfuehrer-schutz.de.md#executoren)

### Kontextvorprüfung

[Weiterlesen](ausfuehrer-schutz.de.md#kontextvorprüfung)

### Fünfstundenkontingent-Vorprüfung

[Weiterlesen](ausfuehrer-schutz.de.md#fünfstundenkontingent-vorprüfung)

### Kompakte Sitzungsübergabe statt unbegrenztem Resume

[Weiterlesen](ausfuehrer-abschluss.de.md#kompakte-sitzungsübergabe-statt-unbegrenztem-resume)

### Eskalation bei Stillstand

[Weiterlesen](ausfuehrer-abschluss.de.md#eskalation-bei-stillstand)

### Geprüfter Abschluss

[Weiterlesen](ausfuehrer-abschluss.de.md#geprüfter-abschluss)

### Autorenidentität des integrierten Commits

[Weiterlesen](ausfuehrer-abschluss.de.md#autorenidentität-des-integrierten-commits)

### Git- und Beads-/Dolt-Grenze

[Weiterlesen](ausfuehrer-abschluss.de.md#git--und-beads-dolt-grenze)

