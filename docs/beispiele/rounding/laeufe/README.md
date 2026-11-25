Deutsch · [English](README.en.md)

# Aufgenommene Läufe des Beispiels rounding

Einzelfälle, keine Messung. Jeder Lauf, der gestartet wurde, steht hier.
Alle Läufe am 2026-11-22 mit dem Paket
`implement_recheck.toml` (heute unter `workflows/implement_recheck/`;
ki-dev dec805d, Aufruf
`ki-dev -f implement_recheck`) und dem Profil aus
`examples/rounding/profile.toml`; Wegwerf-Repo je Lauf mit
`examples/anlegen.sh rounding VORGANG`.

| Lauf | Vorgang | Profil | Verlauf | Halt | Aufrufe |
|---|---|---|---|---|---|
| [rounding-1](rounding-1/) | clean | unverändert | Umsetzer done, Tests grün, Prüfer PASS, recheck ok, Übernahme nach main | nein | 2 |
| [rounding-2](rounding-2/) | contradiction | unverändert | Umsetzer meldet `blocked` (Tests widersprechen sich, Wortlaut in `haltgrund.txt`); der Mensch schreibt die Entscheidung in die Kriterien (kaufmännisch, 250 → 300) und setzt mit `resume … --answer '{"event":"correct"}'` fort; der Umsetzer ändert danach `test_rounding.py` (`test-aenderung.txt`); PASS, Übernahme | ja, Entscheidung des Menschen | 3 |
| [rounding-3](rounding-3/) | clean | `max_agent_calls = 1` | Umsetzer done, Tests grün, dann Halt vor dem Prüfer | ja, „Aufrufgrenze erreicht: 1“ | 1 |

Umsetzer: codex gpt-6-luna low; Prüfer: claude sonnet low (beide im
Agenten-Container; die CLI-Versionen je Lauf stehen in `lauf.txt`, der
Pin in `src/ki_dev/tool-versions.json` ist inzwischen neuer).

Je Lauf liegen im Ordner: `history.txt` (Ausgabe von
`ki-dev -f implement_recheck history`; den Startbefehl nennt `lauf.txt`), `events.jsonl` (Ereignisprotokoll),
`profile.toml` und `lauf.txt` (Datum, Commit, Modelle, Ablauf in einem
Satz). rounding-1 enthält dazu die Übergaben an Umsetzer
(`handoff-worker.md`, 906 Zeichen) und Prüfer (`handoff-review.md`,
1539 Zeichen), rounding-2 die Übergabe nach der Entscheidung
(`handoff-worker-after-decision.md`, 1173 Zeichen), den Haltgrund des
Umsetzers (`haltgrund.txt`) und die Teständerung mit Commit und Urheber
(`test-aenderung.txt`). Jede Rolle liest dazu den Vorgang mit `bd show`.

Frühere Aufnahmen auf älteren Ständen sind ersetzt. Auf dem Stand davor
hielt rounding-1 an, weil `bd` im Agenten-Container älter war als die
Datenbank des Vorgangs; behoben in 66b5cd5 (Image baut `bd` aus dem
gepinnten Stand).

Was die Läufe nicht zeigen: einen Befund des Prüfers. In keinem der drei
Läufe fand er etwas; der Weg Befund → Korrektur ist in
`docs/beispiele/schichten/laeufe/schichten-2/` belegt.
