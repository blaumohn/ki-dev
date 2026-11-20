# Ausführer-Architektur: was fehlt (Quelle für Kartierung)

Stand 2026-10-14, Sitzung zu `ki-dev-ablauf-ige.6.4`. Quelle für
Kartierung → Graph → Materialisierung → Umsetzung. Noch keine Beads.

## Ziel

- Vor der GitHub-Veröffentlichung ist die Architektur **wahr**: kein
  Teil-Scheinmodell, kein zweiter Ausführer neben dem Gerüst.
- Das Gerüst ist eine kohärente Grundlage mit getrennten
  Untersystemen, jedes mit eigener Begriffswelt; darauf baut man
  Abläufe und Profile, testet, probiert, passt an. Beispiele späterer
  Untersysteme: Projektmanagement (Beads, Graph-Durchgang), adaptive
  Steuerung (nichtdeterministische Rückmeldung, statistische
  Schätzer), Spiegelrollen (Agenten passen das System an).
- Alle bestehenden Merkmale bleiben (Token-, Kontingent-,
  Budgetgrenzen usw.).
- Betrieblich: README-Umbautest besteht (Epic 5wl.1);
  `implement_review` aus dem Paket-Repo läuft weiter; neue Abläufe
  entstehen in Paket-Repos.

## Schichten und Orte

```
Ablauf (TOML)      Zustände, Kanten, cond/unless, Rundengrenzen
  ↑ Paket-Ops      RunModel-Unterklasse: zählt, liest Laufdaten
Runner-SM          run.toml: hold → start → artifact_saved | failed
  ↑ SM-Ops         RunModel: Wächter/Aktionen, nie extern, sofort
Wirkungen          Dispatch (Übergaben), BoundOperations (Katalog)
  ↓                = SCXML <invoke>: extern, dauert, kann abbrechen
Executor/Adapter   claude, codex, manual, mock: Text rein, Text raus;
                   misst (Kontext, Kontingent, Verbrauch)
```

Regeln:

1. Fachliche Entscheidung (was `fix` bedeutet, wann Mensch) →
   Ablauf. Schutz für jeden Ablauf gleich → Gerüst.
2. Was die SM direkt aufruft, wirkt nie nach außen.
3. Dispatch übersetzt nur (Zustand/Ereignis ↔ Prompt/Antwort),
   entscheidet nichts.
4. Grenzen: **Messen** = Wirkung (Adapter); **Vergleichen** =
   Wächter in der SCXML; **Grenzwerte** = Profil-Daten.

Beispiel Kontextgrenze (heute in Python `_context_guard` versteckt):

```
Adapter misst  → 85_000
Ereignis       → measured {context: 85000, quota_left: 8.0}
run.toml       measured cond=within_limits   → start
               measured unless=within_limits → halt.stopped
Profil         max_context_tokens = 80_000 → Halt, sichtbar als Kante
```

Ablauf eines Turns (Beispiel `implement.review`):

```
SM hold op-00000042 (attempt run7:3) → [measured] → start
Dispatch: role review → claude → ask → '{"event":"fix",…}' → read
SM artifact_saved → Ablaufkante review --fix--> correction
```

## Lücken: alter Ausführer → Zielort

Alt: `flow_ops/implement/runtime.py` (~1300 Z.), `machine/`,
`run_machine.py`, `record.py`, `runner/safety.py`. Neu:
`runner/package.py` + `runner/dispatch.py` haben davon nichts.

| Merkmal (Standardwert) | Zielort |
| --- | --- |
| Kontextgrenze `max_context_tokens=80_000` | Messung Adapter, Ereignis + Wächter run.toml, Wert Profil |
| Kontingentreserve `min_remaining_percent=10.0`, Delta `20.0` Pp. | wie oben |
| Budget `max_agent_calls=6`, `max_fresh_tokens=1e6`, `max_claude_cost_usd=3.0`; Reservierung `call_id` vor `start`, Buchung danach | Wirkung (Ledger) + `pending.call_id` (SM-Op `begin_operation`) |
| Schutzhalt, Fortsetzung am Zustand | run.toml (`failed` → `stopped`, `resume`) |
| Prozessfehler `process_retries=3`, Protokollfehler `protocol_attempts=3` | run.toml (ablaufneutral) |
| Halt-Notiz (`handoffs/r0003-rev000042`) | Gerüst, bei jedem Halt |
| `handoffs/turns/<operation_id>-<rolle>.md` | Dispatch → RunStore |
| Rundengrenze `changes_rounds=5`, `worker_attempts=12` | Ablauf-Kante + Paket-Wächter |
| `changes_refused` (`max_failed_corrections=2`), `stagnation` (`max_stagnant_changes=3`, gleiche `requirement_ref`) | Ablauf-Kante + Paket-Wächter |
| leeres Ergebnis `delta_effective` | Ablauf; **offen:** Vorlauf-Ereignis (`checks_empty`) oder eigener Wächter |
| Finalisierung freeze → finalize_history → verify_final → integrate | Muster-Variante nach PASS + `[op.*]` in ops/ |
| `-f implement` start/resume/status | PackageRunner + Dispatch, Executoren aus Profil |

## Vorschlag Schnitt (für die Kartierung)

1. Gerüst: Messung als Ereignis, Grenzwächter in run.toml, Ledger
   als Wirkung, Schutzhalt.
2. Gerüst: Wiederholung Prozess-/Protokollfehler, Halt-Notiz.
3. Paket/Muster: Rundengrenze, `changes_refused`, `stagnation`,
   leeres Ergebnis.
4. Muster + ops: Finalisierung.
5. Umstellung: ein `flow/implement.toml`, `-f implement` auf dem
   einen Ausführer, `implement_review.toml` und alter Ausführer weg,
   Tests (~15 Dateien: safety, context_guard, quota_guard, usage_*,
   runner_runtime …) auf neuen Pfad, Doku.

Erledigt in dieser Sitzung: ige.6.6 (Umbenennung `answers.py`,
`PackageOps`), ige.6.5 (Antwortformat in Schreib-/Korrekturvorlagen;
Tests ignorieren `KI_DEV_FLOW_PATH` der Umgebung). Das Paket-Repo
`.local/ablaufpakete` hat die neuen Vorlagen noch nicht.

## Techniken von ki-dev step im Betrieb

Stand c22b0a4, aus dem Code (`ki-dev-ablauf-9rsa`). Betrieb ist der
neue Pfad `-f implement`: `runner/cli.py:_runner` baut
`step/projection.py:Rendering` und `Package` wie step; die Bausteine
rendert `step/turn.py:hand_over` → `runner/turns.py:render_turn`.
Der alte Pfad (`legacy_implement.toml`, `flow_ops/implement/turns.py`)
steckt keinen Baustein ein; er entfällt mit dem Lösch-Bead.
Folgebead-IDs trägt der Verwalter nach.

| Technik | in step | im Betrieb | Folgebead |
| --- | --- | --- | --- |
| `finding_classes` | `ops/context/blocks.py:_finding_classes` über `step/projection.py:Rendering.text` | vorhanden: `runner/cli.py:_runner` (dieselbe `Rendering`) | – |
| `epic_sections` | `blocks.py:_epic_sections` über `Rendering.text` | vorhanden: `runner/cli.py:_runner` | – |
| `source_refs` | `blocks.py:_source_refs`; deklariert nur in `flow/map.toml`, `flow/graph.toml` | vorhanden: `Rendering.text` (generisch, `issue.source_refs`) | – |
| `criteria` | `blocks.py:_criteria` über `Rendering.text` | vorhanden: `runner/cli.py:_runner` | – |
| `next_steps` | `blocks.py:_next_steps`; Kante aus `review/answers.py:ReviewOps.subject` | vorhanden: `runner/cli.py:_runner` | – |
| `attempt` | `blocks.py:_attempt`; `Rendering.text` setzt `TurnInput.attempt` nie, Zeile bleibt leer | anders: Kennung nur an den Executor, `runner/dispatch.py:Dispatch` (`handoff.attempt`), nicht im Text | Versuchskennung in der Übergabe: `Rendering.text` erhält `attempt` aus `runner/package.py` (pending); Test: Übergabe nennt `run:n` |
| `reading_hint` | `blocks.py:_reading_hint`; gesetzt nur in `step/map.py:map_handoff` | fehlt; gewollt: gehört zum Sitzungsimport (Handübergabe, siehe unten) | – |
| `report` | `blocks.py:_report`; Bericht aus `review/answers.py:_checks` | vorhanden: `runner/cli.py:_runner` (`Call.checks`, `command_runner`) | – |
| `report_followup` | `blocks.py:_report_followup` (Muster `flow/patterns/review.toml`) | vorhanden: dieselbe `ReviewOps.subject` | – |
| `guidelines` | `blocks.py:_guidelines`; Auswahl `step/boundary.py:guideline_choice` | vorhanden: `runner/cli.py:_runner` ruft `guideline_choice`; Rest (Rolle, Review-Vorlage) in `ki-dev-ablauf-8l7p` | ki-dev-ablauf-8l7p |
| `feedback_review` | `blocks.py:_feedback`; Rückmeldung aus `review/answers.py:_done` | vorhanden: `ReviewOps.subject`; Menschenantwort `runner/resume.py` (`feedback`) | – |
| `feedback_repair` | `blocks.py:_feedback` wie oben | vorhanden: wie `feedback_review` | – |
| `human_note` | `blocks.py:_human_note` (fester Text) | vorhanden: Muster `review.toml` über `Rendering.text` | – |
| `decision_bead` | `blocks.py:_decision_bead` (fester Text) | vorhanden: Korrektur nach menschlicher Entscheidung | – |
| `finding` | `blocks.py:_finding`; Befund aus `review/answers.py:_checks` | vorhanden: `ReviewOps.subject` (`finding`) | – |
| `control` | `blocks.py:_control`; Vorschlag aus `review/answers.py:ReviewOps._verdict` | vorhanden als Text; Anwendung siehe Prüfsteuerung | – |
| Basisgrenze `base_max_chars` | `step/projection.py:step_output` (`load_base_max_chars`), `step/turn.py:hand_over` | vorhanden: `runner/cli.py:_runner` (`Rendering(..., load_base_max_chars)`) | – |
| Vorlauf mit Bericht | `review/answers.py:_checks` mit `step/package.py:Call.preflight` | vorhanden: `runner/cli.py:_runner`, Befehle aus Profil `[[tests]]`, `container_process` | – |
| Prüfsteuerung (`--preflight-args`, `--preflight-skip`) | `step/options.py:preflight_request`, `step/cli.py:run_step` | fehlt: `runner/cli.py:_runner` setzt `Call.preflight` nicht (`NO_PREFLIGHT_OPTIONS`); vorgeschlagene `control` wird nur angezeigt | Prüfsteuerung im Betrieb: `resume`/`answer` nehmen Optionen an oder übernehmen `control`; nächster Vorlauf nutzt sie; Test mit Mock-Executor |
| Rückmeldung `feedback_max_chars` | `step/feedback.py:load_feedback_max_chars`, `review/answers.py:_done` | vorhanden: dieselbe `ReviewOps.read` | – |
| Sitzungsimport (`map`-Form) | `step/forms.py:map_form`, `step/map.py:map_handoff`, `step/source.py:store_source` | fehlt; gewollt: Handübergabe einer Mensch-Sitzung, kein Executor-Schritt; Betrieb hält am `manual`-Halt | – |
| Positionsprüfung, Exitcodes | `step/cli.py:_check_position`, `step/cli.py:_output` | anders: `runner/cli.py:_abort` (Fehlermeldung, Halt); gewollt, Betrieb hat Laufzustand statt Position | – |

## Antwortform und Zugriff je Übergabe

Ein Halt im Zustand `source` beendet den Lauf ohne Integration.
`resume` nimmt dort keine Antwort entgegen. Die angezeigte Kante
`imported` beschreibt den manuellen Folgeschritt; nach Ergänzung des
Beads beginnt die Umsetzung mit einem neuen Lauf.

Geschlossen (ige.6.4.37): Das Paket liefert `output_schemas` aus
seinem Antwortvertrag. Beim Laden fehlt ein Schema für eine
JSON-Übergabe: Ladefehler vor dem Executor-Aufruf. Dispatch reicht
das Schema über `TurnPrompt` und `AgentSession` an `TurnRequest`
weiter; Codex nutzt `--output-schema`, Claude `--json-schema`.
Der Ablauf definiert den Zugriff je Rolle unter `[roles.NAME]` mit
`beads` und `worktree`. Der Runner begrenzt den Dateizugriff zusätzlich
durch das Profil; weder die Phasenart `kind = "review"` noch der Rollenname
bestimmen Rechte. Der optionale Rollenzweck `purpose` ordnet Verbrauch zu,
auch er erteilt keine Rechte.
manual, inbox und mock lassen das Schema unberücksichtigt.

## Live-Nachweise im neuen Pfad

Die folgenden Zeilen der Tabellen oben haben zusätzlich echte
Sitzungstests in [test_live_features.py][live-features]. Jeder Fall
läuft mit Codex Terra und Claude Haiku aus `tests/live/support.py`.
Die jeweils andere Rolle antwortet fest über das Mock-Profil.
Ohne `KI_DEV_LIVE=1` werden alle Fälle vor den Fixtures übersprungen.
Das Profil begrenzt jeden Fall auf drei Agentenaufrufe.

| Tabellenzeile | Live-Test |
| --- | --- |
| Kontextgrenze `max_context_tokens` | `test_measurements` |
| Kontingentreserve und Delta | `test_measurements` |
| Budget `max_agent_calls` und Verbrauchsbilanz | `test_measurements` |
| Budget ([error], vierter Aufruf) | `test_agent_call_limit` |
| Schutzhalt, Fortsetzung am Zustand | `test_decision_resume_answer` |
| Rundengrenze, zwei Runden | `test_correction_reuses_session` |
| Halt-Notiz | `test_decision_resume_answer` |
| Protokollfehler | `test_review_protocol_first_attempt` |
| `attempt` | `test_correction_handoff` |
| `feedback_repair` | `test_correction_handoff` |
| `guidelines` | `test_worker_handoff` |
| `criteria` | `test_review_handoff` |
| `next_steps` | `test_worker_handoff` |
| `report` | `test_review_handoff` |
| `finding_classes` | `test_review_handoff` |
| `--preflight-skip` | `test_resume_preflight_skip` |
| Antwortform je Übergabe | `test_review_protocol_first_attempt` |
| Zugriff je Übergabe (`Access.READ`) | `test_review_read_only` |
| Finalisierung bis integrate | [test_live_run.py][live-run] |

[live-features]: ../tests/live/test_live_features.py
[live-run]: ../tests/live/test_live_run.py

Die Korrektur prüft Sitzungskennungen beider Verbrauchsnachweise
gegen `sessions/worker.json` und zwei Runden im Ereignisprotokoll.
Der separate Test `test_correction_handoff` prüft Rückmeldung und
verschiedene Versuchskennungen in den gespeicherten Übergaben.
Der Halt nach `decision` heißt laut Host-Laufausgabe im neuen Pfad
`awaiting_input` am Zustand
`implement.decision`; `resume --answer` endet mit `finished`.
Der übersprungene Vorlauf bleibt ein Teillauf und darf kein PASS
liefern; deshalb hält sein Test erneut mit `decision`.

Die Übergabetests verlangen gespeicherte Originaltexte im Laufordner;
sie rendern fehlende Texte nicht nach. Der Messtest verlangt für Codex
den Kontingentnachweis, für Claude Kosten und den Kontextmesswert;
Codex deklariert keine eigene Kontextmessung. Das sind Prüfungen der
vorhandenen Nachweise, keine Änderungen an Adapter oder Wächter.
Host-Ergebnisse und nötige Folgebeads trägt der Verwalter nach.

Die drei Fälle in `tests/live/test_live_container.py` ergänzen den
Nachweis mit Codex Terra und den Markern `live` und `docker`:
leeres `[container]` bis `finished`, Worker-Zeitgrenze mit Halt-Notiz
und `resume --answer`, sowie Kontingentreserve vor Aufrufbuchung.
Der Vorlauf nutzt `python` aus dem Container-PATH und prüft die
Container-Kennung. Fehlende Docker-CLI oder ein unerreichbarer Daemon
führen vor Projektaufbau und Agentenaufruf zum Skip mit Grund.
Die Kontingentprüfung erwartet einen echten aktuellen Kontowert mit
weniger als 99 Prozent Rest; fehlende oder zu niedrige Nutzung wird
nicht durch erfundene Messwerte ersetzt. Ein unbekannter Verbrauch
nach Timeout kann die Fortsetzung sperren; der Live-Test verlangt
trotzdem den erfolgreichen Abschluss und macht diese Lücke sichtbar.
Diese Tests wurden hier ohne Live-Opt-in geprüft; den Host-Nachweis
und nötige Folgebeads liefert der Verwalter.

Host-Befund des Verwalters vom 2026-11-14, 02:49–02:54 UTC:
Codex Terra lieferte vier grüne und sechs rote Fälle. Die roten Fälle
betrafen Testannahmen zum Haltstatus, ignorierte Preflight-Ablagen
und fehlende Übergabetexte. Die Statusprüfung nutzt deshalb
`awaiting_input`. Der damalige Git-Statusvergleich der
Lesezugriffsprüfung wurde nach dem zweiten Host-Lauf ersetzt
(siehe unten).

`test_worker_handoff`, `test_review_handoff` und
`test_correction_handoff` prüfen die vor dem Executor-Aufruf
gespeicherten UTF-8-Originaltexte unter `handoffs/turns/`.
Eine Wiederholung derselben Operation mit gleichem Text verwendet
dieselbe Datei; geänderter Text erhält den Zähler `-2`, `-3` usw.
vor `.md`, ohne ältere Texte zu überschreiben. Übergaben ohne Rolle
tragen `none` im Dateinamen. Nicht schreibbare Ablage hält den Lauf
vor dem Executor-Aufruf an. Die Kriterienprüfung im Review verlangt
die von `criterion_line` gelieferten Referenzen wie `AC1`; den
Kriterientext liest der Reviewer im Bead.

Host-Lauf 2 des Verwalters vom 2026-11-14, 03:01–03:07 UTC:
Codex Terra lieferte sieben bestandene, drei erwartete Xfails
(`ige.6.4.43`) und einen fehlgeschlagenen Lesezugriffstest. Dessen
Sentinel lag unversioniert im Arbeitsbaum und wurde erst vom
Worker-Commit aufgenommen; dadurch änderte sich ihr Git-Status
ohne Schreibzugriff durch das Review.

Die Sentinel-Datei wird jetzt im Projekt-Setup versioniert, bevor
der Arbeits-Worktree und der Lauf entstehen. Der Test verlangt vor
dem Lauf genau einen Setup-Commit für `REVIEW-SENTINEL.txt`. Nach
dem Lauf müssen Inhalt und `git log -- REVIEW-SENTINEL.txt`
unverändert sein. Zusätzliche Commits an anderen Dateien und
ignorierte Preflight-Ablagen beeinflussen diesen Nachweis nicht.
Ein Arbeitsbaumvergleich über Worker und Review entfällt.

Entscheidung des Verwalters nach Runde 3: Nach dieser Anpassung gilt
AC3 durch den Host-Lauf als belegt. Der Verwalter prüft den
Lesezugriffstest nach der Integration erneut. Hier wurden keine
weiteren Live-Aufrufe ausgeführt.
