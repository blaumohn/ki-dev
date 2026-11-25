# CLI-Executor-Adapter

Dieses Dokument beschreibt den ausfuehrbaren Vertrag der beiden
Executor-Adapter (`ClaudeCliAdapter`, `CodexCliAdapter`) und die von
ihnen verwendete CLI-Syntax.

## Gemeinsamer Turn-Vertrag

Modul `ki_dev.adapter.executors.contract`

Ein *Turn* ist genau ein synchroner Prozessaufruf. Das Prozessende
ist die Schrittgrenze. Die Kontrollschleife kennt nur die folgenden
Typen und keinerlei Claude-/Codex-spezifische Argumente.

| Typ | Zweck |
| --- | --- |
| `TurnRequest` | Pflichteingaben sind `session_id` (`None` für eine neue Sitzung), `message`, `model`, `effort` und `workdir`. Optional sind `env`, `budget`, `access`, `output_schema` und `process`. |
| `Access` | `READ` / `WRITE` / `HOST`. Der Adapter setzt die CLI-Rechte für lesenden oder schreibenden Zugriff beziehungsweise vollen Hostzugriff. Mit `None` gilt die CLI-Einstellung. |
| `TurnBudget` | Interne Claude-Turn-/Kosten-/Kontextgrenzen, gemeinsamer Timeout und `max_usage_delta_percentage_points` (Aufgaben-Delta-Budget des 5h-Kontingents, siehe unten) |
| `Effort` | `LOW` / `MEDIUM` / `HIGH` |
| `TurnResult` | Ausgabe mit `status`, `exit_code`, `stdout`, `stderr`, `argv`, `duration_s` und `error`, optional `usage`, `usage_event` und `session_id` (bei neuer Sitzung die von der CLI genannte ID) |
| `TurnStatus` | `OK` / `NONZERO_EXIT` / `TIMEOUT` / `START_ERROR` |
| `ContextMeasurement` | Sitzungsbezogener Kontextmesswert: `status` (`ContextStatus`), optional `tokens`, `detail` |
| `ContextStatus` | `MEASURED` / `UNSUPPORTED` / `UNAVAILABLE` |
| `QuotaMeasurement` | Kontobezogener 5h-Kontingentmesswert: `status` (`QuotaStatus`), optional `used_percent`, `resets_at`, `detail` |
| `QuotaStatus` | `MEASURED` / `PENDING` / `UNSUPPORTED` / `UNAVAILABLE`. Bei deklarierter Kontingentmessung prüft der Ausführer `MEASURED` gegen die Grenzen. `PENDING` lässt den Aufruf zur Messung zu. `UNSUPPORTED` und `UNAVAILABLE` halten den Lauf an. |
| `Executor` | Protokoll mit `name`, `capabilities`, `send_turn(request: TurnRequest) -> TurnResult`, `measure_context(session_id: str) -> ContextMeasurement` und `measure_quota(session_id: str \| None) -> QuotaMeasurement` |
| `Measure` | `context` / `quota` / `budget` / `calls`. Ein Transport nennt mögliche Messungen in `capabilities`, ein Executor deklariert verlangte Messungen in `measures`. |
| `ExecutorSpec` | Deklarierter Executor: `name`, `transport`, `measures` |

Ein Adapter liefert mit `measure_context`/`measure_quota` nur den
Messwert. Freigabe, Halt und Persistenz einer erreichten Kontext- oder
Kontingentgrenze entscheidet ausschliesslich die Orchestrierung
(Wächter `within_limits` in `runner/run.toml`, Vergleich in
`runner/limits.py`, siehe
[ausfuehrer.de.md](ausfuehrer.de.md#kontextvorprüfung) und
[ausfuehrer.de.md](ausfuehrer.de.md#fünfstundenkontingent-vorprüfung)),
nie der Adapter selbst und nie eine Selbsteinschaetzung des Agenten.

`TurnStatus` ist disjunkt: Erfolg, Nicht-null-Exit, Timeout und
Prozessstartfehler sind eindeutig unterscheidbar. Es gibt keine
stillen Fallbacks; jeder Nicht-Erfolg traegt eine `error`-Meldung.

### Executor-unabhaengiger Einstieg

Modul `ki_dev.adapter.executors.dispatch`

Die Kontrollschleife arbeitet mit dem Transportnamen. Die Hilfsfunktion
für einen Turn in einer bestehenden CLI-Sitzung wählt anhand dieses
Namens die konkrete Adapterklasse.

```python
def send_turn(
    transport: str,
    *,
    session: str,
    message: str,
    model: str,
    effort: Effort,
    workdir: Path,
    env: dict[str, str] | None = None,
    **adapter_kwargs: object,
) -> TurnResult:
    ...
```

* `cli_transports()` liefert die Zuordnung von Transportnamen
  (`claude-cli` und `codex-cli`) zu Adapterklassen.
* `send_turn` reicht `**adapter_kwargs` an
  `build_executor(transport, **adapter_kwargs)` weiter, das den Adapter erzeugt.
* `build_executor` setzt einen bekannten Transportnamen voraus. Bei jedem
  unbekannten Namen bricht die Auswahl mit `ValueError` ab.

Welcher Executor-Name (`claude`, `codex`, `openai-http`, `manual`, `inbox`, `mock`)
welchen Transport nutzt und welche Messungen der Ausfuehrer verlangt,
steht als Daten in `src/ki_dev/adapter/executors.toml`
(`ki_dev.adapter.registry`, siehe
[ausfuehrer.de.md](ausfuehrer.de.md#executoren)).

Jedes executor-spezifische CLI-Argument bleibt vollstaendig im
jeweiligen Adapter.

### Gemeinsamer Prozesslauf

Modul `ki_dev.adapter.executors.process` (`run_cli_turn`)

* `run_cli_turn` startet den externen Prozess über **Plumbum**
  (`plumbum.local[...]`) und übergibt `stdin` mit `command << stdin`.
  Die CLI liest darüber die Nachricht.
* Der Prozess erbt die Umgebung des Aufrufers samt der bereits
  eingerichteten CLI-Anmeldung. Es findet keine
  API-Schluesselverwaltung und kein Login statt.
* `plumbum.CommandNotFound` und `OSError` (nicht ausfuehrbare CLI)
  -> `START_ERROR`.
* `plumbum.commands.processes.ProcessTimedOut` -> `TIMEOUT`. Der
  Prozess wird beendet; `stdout`/`stderr` bleiben leer (Plumbum gibt
  bei Timeout keine Teilausgabe heraus).
* Exitstatus `0` -> `OK`, sonst -> `NONZERO_EXIT` (`run(retcode=None)`
  laesst jeden Exitcode zu, statt eine Ausnahme zu werfen).

Der Standard-Timeout ist `DEFAULT_TIMEOUT_S = 900` Sekunden und pro
Adapterinstanz ueberschreibbar.
`AgentSession` übergibt ein `TurnBudget`. Dessen Standardtimeout beträgt
180 Sekunden. Für den Aufruf gilt die kürzere Frist aus Budget und Adapter.
Alle Zeit- und Kostengrenzen muessen positiv und endlich sein.

### Versionsprobe teilt sich die Zeitgrenze mit dem Turn

Modul `ki_dev.adapter.executors.base` (`CliAdapter.send_metered_turn`)

Ein budgetierter Turn (`TurnRequest.budget` gesetzt) fuehrt vor dem
eigentlichen Prozessaufruf `<cli> --version` aus, um die tatsaechlich
ausgefuehrte CLI-Version nachzuweisen (siehe `cli_version_pin`
unten) statt sie aus dem gepinnten Bezugsstand zu behaupten. Probe und
Turn teilen sich EINE gemeinsame Zeitgrenze (`budget.timeout_s`, siehe
oben) statt sie zu verdoppeln:

* Die Probe erhaelt hoechstens `VERSION_PROBE_TIMEOUT_S = 10` Sekunden
  (eine lokale Versionsausgabe braucht keine Modell-/
  Netzwerklaufzeit).
* Der Turn erhaelt danach nur noch die verbleibende Restzeit der
  Rollen-Frist, nicht erneut die volle Frist.
* Ist die Frist bereits durch die Probe aufgebraucht, startet kein
  Turn-Prozess mehr; das Ergebnis ist `TurnStatus.TIMEOUT` ohne
  `claude_result()`/`codex_result()`-Nachbearbeitung (die ist fuer ein
  tatsaechliches Prozessergebnis gebaut).

Meldet die Probe eine andere Version als `cli_version_pin` oder keine
lesbare Version, liefert der Adapter `TurnStatus.START_ERROR`. Die Meldung
setzt für eine nicht lesbare Version `unbekannt` ein.

```text
<CLI> <ermittelte Version> ist nicht geprüft, erwartet <geprüfte Version> (tool-versions.json); Aufruf nicht gestartet
```

Der Verbrauch einer ungeprüften Version waere nur ein
`PARTIAL`-Beleg, der jede weitere Reservierung des Laufs sperrt
(Sicherheitsvertrag: ein unverifizierter Anbieterstand sperrt reale
Ausfuehrung). Bei dieser Ablehnung vermerkt die Bilanz `started: false`.
Ein so gekennzeichneter Aufruf zählt als verbrauchsfrei und bleibt bei
der Bilanzprüfung für weitere Reservierungen außer Ansatz.
Nach `make setup-agents` (geprüfter Stand in `.venv/bin`) setzt
`resume --answer "…"` den Lauf fort.

## Antwortschema

`TurnRequest.output_schema` lässt die CLI die Form der Antwort erzwingen;
`None` lässt sie frei. Claude erhält `--json-schema <JSON>`, Codex
`--output-schema <Datei>` (Datei nur für diesen Aufruf, außerhalb des
Worktrees). Beides gilt auch beim Fortsetzen einer Sitzung.

Beobachtet mit Claude Code 2.1.316 und codex 0.166.0 (Fixtures:
`tests/golden/executors/`):

* Beide CLIs lehnen ein oberstes `allOf` mit HTTP 400 ab. Für das
  Review-Schema entfernt `cli_schema` daher das oberste `allOf` mit den
  `if`/`then`-Regeln. Die CLI-Form für Codex führt jedes Feld in
  `required` und setzt für jedes Objekt `additionalProperties: false`.
  Optionale Angaben stehen in der CLI-Form als Pflichtfelder, die
  `null` annehmen.
* Claude liefert die Antwort über ein eigenes Werkzeug
  (`StructuredOutput`) und legt sie in `structured_output` des
  `result`-Ereignisses ab; `claude_result` bevorzugt dieses Feld. Es läuft
  auch mit `--tools Read,Grep,Glob`.
* Codex liefert sie als letzte `agent_message`.

Ein abgelehntes Schema führt zu einem Turn-Fehler. ki-dev prüft die
Review-Antwort selbst. `unwrap_json_fence` entfernt vor dem Einlesen
einen einzelnen umschließenden Codeblock.

## ClaudeCliAdapter

Verwendete CLI: **Claude Code CLI** (`claude`), nachweisbar per
`claude --version`.

* **Versionsstand:** zentral in `src/ki_dev/tool-versions.json`;
  `tests/executors/test_cli_versions.py` vergleicht die lokale CLI damit.

Gebildeter Aufruf:

```
claude --print --output-format <text|stream-json> \
       --model <model> \
       (--resume <session_id> | --session-id <neue UUID>) \
       --effort <low|medium|high> \
       [--tools Read,Grep,Glob | --permission-mode <acceptEdits|bypassPermissions>] \
       [--verbose --max-turns <max_turns> --max-budget-usd <max_budget_usd>] \
       [--json-schema <JSON>]
# message -> stdin
```

* `--print` – nicht-interaktiver Einzeldurchlauf, Antwort nach
  stdout.
* `--resume <session_id>` – setzt eine bestehende Sitzung fort.
* `--session-id <UUID>` – ohne `session_id` legt der Turn eine neue
  Sitzung an; die UUID waehlt der Adapter. Die ID im Ergebnis
  (`TurnResult.session_id`) stammt aus dem `result`-Ereignis von
  `stream-json`; fehlt sie nach einem erfolgreichen Turn, ist das ein
  Fehler. Eine neue Sitzung braucht deshalb ein `TurnBudget`.
* `access` `READ` ohne Container → `--tools Read,Grep,Glob`: nur Lesewerkzeuge, also
  keine Rueckfrage, die `--print` als verweigerte Berechtigung meldet.
  Mit Container (`TurnRequest.process` gesetzt) entfällt die Werkzeugbeschränkung;
  Shell-Rechte kommen aus `docker/agent-settings/access/policy.json`,
  den Schreibschutz setzt der Container durch.
  `WRITE` → `--permission-mode acceptEdits`: Dateiaenderungen ohne
  Rueckfrage; Shell-Befehle brauchen weiterhin eine Freigabe in den
  Claude-Einstellungen.
  `HOST` → `--permission-mode bypassPermissions`: volle Shell auf dem
  Host ([ausfuehrer.de.md](ausfuehrer.de.md#profil-und-start)).
* `--model <model>` – Modellwahl unveraendert aus dem Vertrag.
* `--effort <stufe>` – nativer Effort-Schalter der Claude-CLI
  (gueltige Werte in 2.1.272: `low`, `medium`, `high`, `xhigh`,
  `max`). Die drei Vertragsstufen werden unveraendert durchgereicht.

Mit `TurnBudget` verwendet der Adapter
`--output-format stream-json --verbose --max-turns 12
--max-budget-usd 1.0`, mit den jeweils konfigurierten Grenzwerten.
Die Antwort steht im `result`-Ereignis, der 5h-Wert im
`rate_limit_event` (siehe `measure_quota`).

`measure_context(session_id)` liest die lokale vorbereitete Sitzung
unter `~/.claude/projects/*/<session_id>.jsonl` und liefert den
zuletzt bekannten Kontext als `ContextMeasurement`. Synthetische
Fehler mit Nullusage verschleiern dabei nicht den letzten echten
Kontext. Fehlende, mehrdeutige oder unlesbare Sitzungsdaten ergeben
`UNAVAILABLE` statt einer Ausnahme oder eines erfundenen Nullwerts;
ob das den naechsten Aufruf verhindert, entscheidet ausschliesslich
die Orchestrierung (siehe oben), nicht dieser Adapter. Das Lesen
selbst startet keinen Prozess und ist verbrauchsfrei.

`measure_quota(session_id)` liest den Wert, den der vorige Turn
abgelegt hat. Claude liefert den 5h-Anteil verbrauchsfrei nur mit
einer Antwort: `stream-json --verbose` enthaelt ein `rate_limit_event`
mit `rate_limit_info.unifiedWindows.five_hour.utilization` (Anteil
0..1) und `resetsAt` (verifiziert mit 2.1.272). Der Adapter speichert
ihn nach jedem Turn unter `~/.cache/ki-dev/claude-quota/<session_id>.json`.
Vor dem ersten Turn und nach einem Fensterwechsel gilt `PENDING`: Der
Aufruf laeuft ungemessen, ab dem naechsten greifen Reserve und
Delta-Budget. Ein Turn ohne `rate_limit_event` (Abbruch, Fehler) laesst den letzten Wert stehen
(siehe
[ausfuehrer.de.md](ausfuehrer.de.md#fünfstundenkontingent-vorprüfung)).

Das JSON-Resultat liefert Antworttext und `usage` getrennt. Auch bei
Exitcode 0 gelten `is_error`, ein Fehler-`subtype` oder
`permission_denials` als Nicht-Erfolg. Fehlende Pflichtdaten werden
nicht durch geschaetzte Nullkosten ersetzt. Native Flags und
Ergebnisfelder sind in der
[Claude-CLI-Referenz](https://code.claude.com/docs/en/cli-reference)
und der [Verbrauchsdokumentation](https://code.claude.com/docs/en/agent-sdk/cost-tracking)
beschrieben. Die Flags sind auch im installierten Bezugsstand vorhanden.

## CodexCliAdapter

Verwendete CLI: **OpenAI Codex CLI** (`codex`), nachweisbar per
`codex --version`.

* **Versionsstand:** zentral in `src/ki_dev/tool-versions.json`;
  `tests/executors/test_cli_versions.py` vergleicht die lokale CLI damit.

Gebildeter Aufruf:

```
codex exec [resume <session_id>] \
      --model <model> \
      -c model_reasoning_effort=<low|medium|high> \
      [-c sandbox_mode="read-only|workspace-write|danger-full-access"] \
      [--json] [--output-schema <Datei>] \
      -
# message -> stdin
```

* `exec resume <session_id>` – nicht-interaktive Fortsetzung einer
  bestehenden Sitzung. Ohne `session_id` legt `codex exec` eine neue an;
  ihre ID kommt aus dem Ereignis `thread.started` der `--json`-Ausgabe
  (eine neue Sitzung braucht deshalb ein `TurnBudget`).
* `-c sandbox_mode=…` setzt für `READ` den Wert `read-only`, für `WRITE`
  `workspace-write` und für `HOST` `danger-full-access`. Ohne `access`
  gilt die Codex-Einstellung.
* `--model <model>` – Modellwahl unveraendert aus dem Vertrag.
* `-c model_reasoning_effort=<stufe>` – direkte Uebersetzung von
  `effort` in den Codex-Konfigurationsschluessel.
* abschliessendes `-` – Prompt wird von stdin gelesen.

Mit `TurnBudget` aktiviert der Adapter `--json`. Er extrahiert die
letzte abgeschlossene Agentenantwort und den Verbrauch aus
`turn.completed`. Fehlerereignisse oder fehlende Verbrauchswerte
sind kein Erfolg. `cached_input_tokens` ist eine Teilmenge von
`input_tokens`; in der gemeinsamen Bilanz wird dieser Anteil genau
einmal gezaehlt. Nach `exec resume` behandelt der Adapter `turn.completed.usage`
als Sitzungssumme und kennzeichnet sie als
`cumulative_session`; die Bilanz persistiert den letzten vorher belegten
CLI-Stand derselben Sitzung als Baseline und bucht nur die Differenz.
Der erste Turn einer neuen Sitzung bleibt eine Aufrufsumme. Ohne bekannte
Baseline bleibt `counter_baseline_unknown` sichtbar; der rohe Ergebniswert
wird nicht ersatzweise addiert. Ein reiner Timeout-Deltabeleg ist kein
belegter Sitzungsstand. Bereits gespeicherte alte Aufrufsummen
werden nicht nachträglich umgedeutet.
Die Claude-spezifischen Turn-/Kosten-/Kontextgrenzen
werden nicht als unterstuetzte Codex-Funktionen ausgegeben.
`measure_context` liefert deshalb unveraendert den `UNSUPPORTED`-
Standard aus `CliAdapter`: Codex hat keine mit Claudes
Sitzungsprotokoll vergleichbare lokale Ablage, aus der sich ein
Kontextmesswert unabhaengig belegen liesse. `codex-cli` nennt
`context` deshalb nicht in `capabilities`, der Executor `codex`
deklariert es nicht, und der Kontextwaechter gilt fuer ihn nicht
(siehe [ausfuehrer.de.md](ausfuehrer.de.md#kontextvorprüfung)).

`measure_quota` liest dagegen verbrauchsfrei die lokale Rollout-Ablage
unter `~/.codex/sessions/JJJJ/MM/TT/rollout-*-<session_id>.jsonl`
(`codex_quota.codex_quota`) -- nachgewiesen fuer `codex exec`
(Sitzungsherkunft `codex_exec` im `session_meta`-Ereignis) ebenso wie
fuer interaktive Sitzungen. Codex schreibt dort periodisch ein
`token_count`-Ereignis mit einer `rate_limits`-Momentaufnahme
(`primary`/`secondary`, je `used_percent`/`window_minutes`/
`resets_at`); das 5h-Fenster ist das mit `window_minutes == 300`, nicht
positional `primary`. Gezaehlt wird nur der Kontingent-Topf des Kontos
(`rate_limits.limit_id` `codex`, aeltere Versionen ohne `limit_id`);
andere Toepfe wie `premium` (ohne Fenster) oder modellgebundene mit
eigenem 5h-Fenster werden uebergangen, ebenso Zeilen nur mit
Wochenfenster. Das Kontingent ist kontoweit, nicht
sitzungsgebunden: gemessen wird das zeitlich juengste
`token_count`-Ereignis ueber alle lokalen Rollouts, nicht nur die der
uebergebenen `session_id` -- deren eigene Rollout-Datei dient nur als
Gueltigkeitspruefung (genau eine bekannte Sitzung), nicht als
Messquelle, da eine laenger inaktive eigene Sitzung sonst einen zu
niedrigen, veralteten Wert liefern wuerde. Die Suche (`codex_quota.
_freshest_account_window`) liest jede Rollout-Datei vollstaendig, ohne
Fruehabbruch nach Datei-Aenderungszeit: eine Beziehung zwischen der
Aenderungszeit einer Datei und dem in ihrem Inhalt stehenden
Ereignis-Zeitstempel ist technisch nicht garantiert (Kopien,
Wiederherstellung, verzoegertes Schreiben) und traegt deshalb keine
Suchbegrenzung. Der Vergleich laeuft -- zwischen Dateien und innerhalb
einer Datei -- ueber geparste Zeitwerte, nicht ueber die Zeitstempel-
Strings (unterschiedliche Nachkommastellen-Laenge sortiert als Text
falsch) und nicht ueber die physische Zeilenreihenfolge (eine
chronologisch sortierte Zeilenfolge ist technisch nicht garantiert).

Ein Messwert gilt als aktuell, wenn sein Fenster noch läuft und er
höchstens `MAX_MEASUREMENT_AGE_S` (1800 s) alt ist. Fehlt
ein aktueller Wert, misst wie bei claude-cli erst die Antwort: `PENDING`
fuer eine neue Sitzung (auch ohne jeden Messwert) und nach einem
abgelaufenen oder zu alten Wert; der Aufruf laeuft ungemessen, danach
steht der Wert in seiner eigenen Rollout-Datei. Hat die genannte Sitzung
seit dem letzten Messwert schon ohne Messwert geantwortet oder gibt es
fuer eine genannte Sitzung keinen, liefert Codex fuer dieses Konto keinen
Nachweis: `UNAVAILABLE` statt einer Folge ungemessener Aufrufe. Ein
Ereignis-Zeitstempel merklich in der Zukunft (jenseits
`CLOCK_SKEW_TOLERANCE_S`) gilt als unplausibel (`UNAVAILABLE`). Die
Kontozuordnung der durchsuchten Ablage ist eine Betriebsvoraussetzung.
Die Ablage muss durchgehend demselben Konto zugeordnet sein. Das gilt
auch für eine über `CODEX_HOME` eingerichtete Sitzungsablage. Die
Zuordnung lässt sich technisch nicht prüfen, weil `session_meta` und
`rate_limits` kein Kontomerkmal tragen. Die Altersschwelle mindert das
Risiko zusätzlich. Anders als bei `measure_context` blockiert ein
fehlender Nachweis (`UNAVAILABLE`) hier den naechsten Aufruf
(siehe
[ausfuehrer.de.md](ausfuehrer.de.md#fünfstundenkontingent-vorprüfung)).

## Sitzungstranskripte (Adaptergrenze)

`ki_dev.adapter.executors.transcript` liest die lokale Sitzung eines Anbieters als
neutrales `SessionTranscript` (`agent`, `session_id`, `source_digest`,
`parser_version`, optional belegte `started_at`/`last_activity_at`,
optionaler Projektordner `project` (Claude),
Nachrichten mit `position`, `ordinal`, `role`, `text`, `source_line`,
optionalem `timestamp`, begrenzte Diagnosezaehler). `position` ist die
normalisierte Reihenfolge, `ordinal` die Herkunftsnummer (Claude:
`None`). `validate_transcript` prueft den Typ als Daten im Speicher
gegen einen gemeinsamen JSON-Schema-Vertrag; `require_started_at`
laesst datumsbasierte Ablage ohne belegten Start sichtbar scheitern.
`read_session_transcript(agent, session_id)` verwendet eine eigene
Anbieterzuordnung, unabhängig von `cli_transports()`. `transcript_agents()`
nennt die unterstützten Anbieter `codex` und `claude`.

Alle Codex-Einzelheiten liegen in `codex_sessions.py` (ID-Regeln,
Verzeichnis, Dateisuche) und `codex_transcript.py` (Filter, Pruefungen,
Hash, Formaterkennung); den Leser des aelteren Formats enthaelt
`codex_transcript_legacy.py`, Gemeinsames `codex_transcript_common.py`. Die Suche `find_session_rollout` teilt sich `codex_quota`; die
kontoweite Quota-Semantik (`_freshest_account_window`) liegt dort.

- **Verzeichnis:** `KI_DEV_CODEX_SESSIONS_DIR` (ausdruecklicher
  Sitzungsordner), sonst `CODEX_HOME/sessions`, sonst
  `~/.codex/sessions`. Ein gesetzter, aber leerer Wert ist ein Fehler.
  Die Umgebung wird nur in `read_codex_session` gelesen.
- **ID:** nur `[A-Za-z0-9][A-Za-z0-9_-]*`; keine Pfadseparatoren, keine
  Glob-Metazeichen. Genau ein Treffer, kein neuester-Treffer-Fallback.
- **Formaterkennung:** Je Datei an den Daten, nie an `cli_version`,
  Datum oder Dateiname. Traegt keine Zeile das Feld `ordinal`, gilt das
  aeltere Format (CLI bis 0.146, `parser_version` `codex-legacy-1`),
  sonst das heutige (`codex-dialog-2`) mit allen Pruefungen,
  auch T3, wenn `ordinal` nur auf einem Teil der Nachrichtenzeilen
  fehlt.
- **Aelteres Format:** Benutzer sind `event_msg` mit
  `payload.type=user_message`, Text als String in `payload.message`
  (fehlt oder kein String: T5, leer: T6; Bilder nicht uebernommen).
  `response_item` mit `role=user` (Umgebung, Anweisungen) wird nicht
  gelesen. Assistenten-`message`: `final_answer` ist Antwort,
  `commentary` entfaellt, ein anderer `phase`-Wert ist T5. Fehlt das
  Feld `phase`, ist je Turn nur die letzte solche Nachricht die
  Antwort; fruehere entfallen und zaehlen in `diagnostics`
  (`assistant_without_phase_skipped`). Ein Turn endet am naechsten
  `user_message`, an `event_msg` `task_complete` oder `turn_aborted`
  oder am Dateiende. Reihenfolge ist die Zeilenreihenfolge, `ordinal`
  ist `None` (kein T3); ohne `turn_id` greift T7 nicht.
- **Eingangsvertrag (heutiges Format):** Benutzer-`UserMessage` und
  Assistenten-`final_answer`. T1 (nur eine Rolle), T2 (ungleiche Anzahl) und
  T4 (Rollenbrueche) erscheinen als Zaehler in `diagnostics`. Fehler sind
  T0 (keine Nachricht), T3 (endliches eindeutiges `ordinal`), T5
  (Beinahe-Treffer), T6 (leere Texte), T7 (`turn_id`-Paare bei sauberem
  Wechsel), T8 (ungueltiger Zeitstempel, widerspruechlicher Start) und
  J1 (ungueltiges JSON, auch als Teilzeile am Ende). Abweichungen sind
  Plausibilitaets-/Formatfehler, kein bewiesener CLI-Versionswechsel;
  es gibt keine stille Reparatur.
- **Start:** `started_at` nur aus `session_meta` mit passender
  `payload.id`; nie aus Dateiname, mtime oder Exportdatum.
- **Diagnosen:** nur Pruefcode, Zeile, Feldpfad und Zaehler, hoechstens
  10 Faelle je Pruefung samt Zahl der ausgelassenen; nie
  Gespraechsausschnitte oder Rohereignisse.
- **Ein Lesevorgang:** Die Datei wird einmal als Bytes gelesen; Hash und
  Extraktion beziehen sich auf genau diesen Stand.

Claude-Einzelheiten liegen in `claude_sessions.py` (ID-Regeln,
Projektwurzel, Dateisuche; geteilt mit `claude_context_tokens`) und
`claude_transcript.py`.

Der Transkriptadapter liest und extrahiert den Dialog;
`claude_transcript_schema.py` buendelt die Datenvertraege,
`claude_transcript_content.py` die Inhaltsklassifikation.

- **Verzeichnis:** `KI_DEV_CLAUDE_SESSIONS_DIR` (ausdrueckliche
  Projektwurzel), sonst `~/.claude/projects`; gesucht wird
  `PROJEKT/SESSION_ID.jsonl`. Leerer Wert ist ein Fehler. Der Executor
  (`measure_context`) nutzt weiter fest `~/.claude/projects`. Liegt
  dieselbe ID in mehreren Projektordnern (etwa erst im Container unter
  `/workspace`, dann lokal), ist jede Quelle ein eigener Teil;
  `session_parts.py` nummeriert die Teile nach fruehester Rohzeit,
  Quellen ohne belastbare Zeit zuletzt, bei Gleichstand nach
  Ordnername. Die Suche geht ueber den Katalog
  (`session_catalog.session_sources`); `read_session_transcript`
  lehnt mehrere Teile mit `SessionPartsError` ab,
  `read_session_parts` liefert jeden Teil mit Nummer. Das
  Transkript traegt den Projektordner in `project`; er gehoert nicht
  zur Identitaet. Codex kennt keine Teile, dort bleibt eine doppelte
  ID mehrdeutig.
- **Filter:** menschliche Eingaben (`origin.kind=human`,
  `promptSource` `typed`/`queued`) und `end_turn`-Text. Eine Eingabe,
  die während einer laufenden Antwort getippt wurde, schreibt Claude
  nicht als `user`-Zeile, sondern als Anhang (`type=attachment`,
  `attachment.type=queued_command`); mit `origin.kind=human` und
  `commandMode=prompt` ist sie ein Mensch-Beitrag an ihrer Stelle im
  Protokoll (gezaehlt als `queued_human_prompts`), andere
  Warteschlangen-Eintraege werden nur gezaehlt
  (`queued_commands_excluded`). Das Transkript führt `claude-dialog-2`
  als `parser_version`. Assistant-Text
  mit `stop_reason=tool_use` oder explizitem `stop_reason=null`
  (laufende/unterbrochene Antwort) wird als Zwischenstand gezaehlt
  und ausgelassen; die Eingabe bleibt ohne `end_turn` offen.
  Aufgabenmeldungen nur bei belegter technischer Herkunft
  (`origin.kind=task-notification`, `promptSource=system`,
  `turnOrigin=task_notification`) ausgelassen und gezaehlt; bei
  aelteren Claude-Versionen darf `turnOrigin` fehlen, dann belegen
  `origin.kind` und `promptSource` die Herkunft allein.
  Slash-Befehlszeilen werden nur ohne jede Herkunftsangabe ausgelassen.
  Der Adapter lässt Verdichtungszusammenfassungen mit beiden Kennzeichen
  (`isCompactSummary` und `isVisibleInTranscriptOnly`) ohne `origin` und
  `promptSource` aus. Ab Claude-CLI 2.1.331 darf `turnOrigin` mit dem Wert
  `human` oder `task_notification` dabeistehen. Menschliche Zitate
  (auch mit fuehrendem Tag) bleiben. Jede `sessionId` muss der
  angeforderten Sitzung entsprechen. Unbekannte Herkunft, ungueltiges
  JSON, Schema- und Kettenfehler sowie leere Transkripte sind Fehler.
  Wiederholte Rollen und offene Eingaben sind gueltig und gezaehlt.
  Im lokalen Bash-Modus zählt der Adapter die vollständig umschlossene
  `bash-input`-Zeile ohne Herkunftsangabe und die Ausgabe aus `bash-stdout`
  und `bash-stderr` mit `turnOrigin=human` ohne `origin` und `promptSource`
  als lokale Befehlszeilen und lässt sie aus.
  Ebenso zählt und überspringt er einen getippten Slash-Befehl ohne
  Befehls-Tag: eine `user`-Zeile mit `origin.kind=human`, aber ohne
  `promptSource` und `turnOrigin`, deren Inhalt ein String aus `/` und
  einem Befehlsnamen ist (ohne Leerraum und ohne weiteres `/`, danach
  Ende oder Leerraum mit Argumenten), etwa `/code-review`. Jede andere
  menschliche Zeile ohne `promptSource` (auch `/etc/hosts fehlt`)
  bleibt eine unbekannte menschliche Herkunft.
- **Zeit:** `timestamp` ist optional; fehlt er, bleibt er fehlend
  (gezaehlt als `records_without_timestamp`), ein ungueltiger Wert ist
  ein Fehler. `started_at` ist der frueheste, `last_activity_at` der
  spaeteste vorhandene Zeitstempel der Sitzungsbeitraege, sonst `None`.

## Effort im Turn-Vertrag

Beide CLIs kennen einen eigenen Effort-Mechanismus: Codex ueber
`model_reasoning_effort`, Claude ueber `--effort`. Der Adapter reicht
die Vertragsstufe jeweils direkt an den nativen Schalter weiter. Es
gibt keine erfundene Ersatzuebersetzung und keinen stillen Verlust
der Angabe.

## Nicht abgedeckt

Controller-/Worker-Zustandsmaschine, Schleifenverkabelung, direkte
OpenAI-/Anthropic-APIs, API-Schluesselverwaltung, Login und
PTY-/Terminalfernsteuerung.
