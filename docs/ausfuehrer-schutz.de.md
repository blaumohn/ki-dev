# Verbrauchsschutz

[Zur Übersicht](ausfuehrer.de.md)

## Beads-Zugriff im Container

Die Ablaufdefinition legt den Beads-Zugriff je Rolle unter `[roles.NAME]`
mit `beads = "none"`, `"read"` oder `"write"` fest. `beads` und `worktree`
sind Pflichtfelder; fehlende oder unbekannte Werte scheitern beim Laden.
Das Gerüst setzt den Beads-Zugriff unabhängig von den Paket-Ops und vom
Dateizugriff des Agenten um.

- `none`: keine `.beads`-Einbindung; im Hauptcheckout verdeckt ein tmpfs die
  Daten unter dem Worktree-Mount.
- `read`: eine Kopie im Laufordner wird schreibbar am ursprünglichen
  Repo-Pfad eingebunden. Embedded-Dolt benötigt Schreibzugriff für LOCK
  und Journal auch beim Lesen. Änderungen erreichen das Original nicht;
  die Kopie wird bei Ende, Halt und Fehler entfernt. Ein fortgesetzter
  Lauf erhält eine neue Kopie.
- `write`: das Original wird schreibbar eingebunden.

Hooks und Konfiguration bleiben schreibgeschützt. Der Launcher erhält nur
den ausgewählten Quellordner (`--beads-source DIR`), keine Rollen- oder
Phasennamen. Ohne diese Option ist der Worktree-Modus ohne Beads-Zugriff.
`implement` und `investigate` deklarieren für beide Rollen `beads = "read"`.
In `map`, `graph` und `materialize` hat `worker` den Beads-Zugriff `write`,
`review` den Zugriff `read`. Die Prüfung der echten Container-Einbindung
erfolgt getrennt von den Tests der Aufrufargumente.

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
Fünfstundenkontingent erreicht (`rate_limit`/HTTP 429/`five_hour`).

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
| `openai-http` | `openai-http` | `budget` |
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

#### Lokales Modell: `openai-http`

`openai-http` spricht ein Modell über die OpenAI-kompatible
Schnittstelle `/v1/chat/completions` an, wie sie llama.cpp-Server,
Ollama und MLX anbieten. Wo der Server läuft (Container oder nativ),
liegt außerhalb von ki-dev; die Gesprächsinhalte bleiben auf dem
Rechner des Servers.

```toml
[worker]
executor = "openai-http"
base_url = "http://127.0.0.1:8080/v1"   # llama.cpp-Server in Docker
model = "qwen2.5-7b-instruct"
timeout_s = 300       # optional, Standard 180
max_tokens = 1024     # optional, sonst Grenze des Servers
temperature = 0       # optional, Standard 0
```

- **Ein Aufruf je Übergabe:** Der gerenderte Prompt geht als einzige
  Nachricht an das Modell, ohne Sitzung. Hat der Zustand ein
  `answer_schema`, geht das Antwortschema als `response_format`
  (`json_schema`) mit. Die Antwort durchläuft dieselbe Antwortprüfung
  wie bei den übrigen Executoren.
- **Keine Werkzeuge, kein Dateizugriff:** Der Executor taugt nur für
  Turns, deren Ergebnis in den Antwortfeldern steht, etwa die Arbeit
  in [`ki_dev:reihe`](ablaufpakete.de.md#ein-auftrag-für-viele-pakete-mit-ki_devreihe).
  Der Prompt muss alles enthalten, was das Modell braucht. Setze in
  `ki_dev:reihe` die Variablen `${package_text}` und `${assignment_text}`
  in die Arbeitsvorlage ein, um Eingabe und Auftrag mitzugeben.
  Zugriffsrechte, Arbeitsverzeichnis und Container gelten für diese
  Rolle nicht.
- **Verbrauch:** Die Tokens aus `usage` der Antwort stehen in der
  Laufbilanz, die Kosten sind 0. Die Anbieterfamilie heißt `local`;
  eine Kontingentprüfung gibt es nicht.
- **Fehler:** Ist der Server nicht erreichbar, antwortet er mit einem
  HTTP-Fehler, überschreitet er die Zeitgrenze, bricht die Verbindung
  ab oder ist der Body seiner Antwort kein gültiges JSON in der Form
  einer Chat-Completion (`choices`, `usage`), endet der Aufruf mit
  einem Fehlerergebnis und Grund, und der Lauf hält an. Außer bei
  einem nicht erreichbaren Server ist der Verbrauch dann unbekannt;
  wie bei den übrigen Executoren startet kein weiterer Aufruf ohne
  Abgleich.
- **Antworttext außerhalb des Schemas:** Erfüllt der Text des Modells
  das `answer_schema` nicht, ist der Aufruf gelungen und gebucht; die
  Antwortprüfung meldet einen Protokollfehler, und der nächste Versuch
  erhält dessen Meldung.

### Kontextvorprüfung

Vor jedem Bau-/Review-Aufruf eines Executors mit `context` und bei
Resume misst der zuständige Adapter
(`Executor.measure_context(session_id)`) den zuletzt bekannten
Sitzungskontext; **Freigabe, Halt und Persistenz entscheidet
ausschließlich die Orchestrierung** (Wächter `within_limits` in `runner/run.toml`, Vergleich in
`runner/limits.py`),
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
ausschließlich die Orchestrierung** (Wächter `within_limits` in `runner/run.toml`, Vergleich in
`runner/limits.py`),
nie eine Selbsteinschätzung des Agenten. Ein Adapter liefert nur den
Messwert.

Zwei unabhängige, gemeinsam ausgegebene Pausengründe (keine
Kurzschluss-Auswertung -- eine erreichte Grenze verdeckt nicht, dass
auch die andere greift, `runner/limits.py:limit_reasons`):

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

Bei `agent_failed` bleibt die begonnene Operation für einen erneuten
Aufruf vorbereitet und der Lauf hält in `paused_interactive`. Der
Agentenfehler wird nicht automatisch wiederholt. Erst die Freigabe durch
den Menschen löst `retry_authorized` aus und lässt den Lauf mit der
vorbereiteten Operation weiterlaufen.
