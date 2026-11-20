# Aufgenommene Läufe des Beispiels rounding

Einzelfälle, keine Messung. Jeder Lauf, der gestartet wurde, steht hier.
Alle Läufe am 2026-11-20 mit dem Paket `examples/pakete/rounding.toml`
(ki-dev e283958) und dem Profil aus `examples/rounding/profile.toml`;
Wegwerf-Repo je Lauf mit `examples/anlegen.sh rounding VORGANG`.

| Lauf | Vorgang | Profil | Verlauf | Halt | Aufrufe |
|---|---|---|---|---|---|
| [rounding-1](rounding-1/) | clean | unverändert | Umsetzer done, Tests grün, Prüfer PASS, recheck ok, Übernahme nach main | nein | 2 |
| [rounding-2](rounding-2/) | contradiction | unverändert | Umsetzer meldet `blocked` (Tests widersprechen sich); Entscheidung im Vorgang (vom Verwalter-Agenten an Stelle des Menschen; `history` nennt die Zeile „Mensch“), `resume … correct`; dann PASS, Übernahme | ja, Entscheidung | 3 |
| [rounding-3](rounding-3/) | clean | `max_agent_calls = 1` | Umsetzer done, Tests grün, dann Halt vor dem Prüfer | ja, „Aufrufgrenze erreicht: 1“ | 1 |

Umsetzer: codex gpt-6-luna low; Prüfer: claude sonnet low (beide im
Agenten-Container, Versionen in `src/ki_dev/tool-versions.json`).

Je Lauf liegen im Ordner: `history.txt` (Ausgabe von
`ki-dev -f rounding history`), `events.jsonl` (Ereignisprotokoll),
`profile.toml` und `lauf.txt` (Datum, Commit, Modelle, Ablauf in einem
Satz). rounding-1 enthält dazu die Übergaben an Umsetzer
(`handoff-worker.md`, 921 Zeichen) und Prüfer (`handoff-review.md`,
1539 Zeichen), rounding-2 die Übergabe nach der Entscheidung
(`handoff-worker-after-decision.md`, 1165 Zeichen). Jede Rolle liest
dazu den Vorgang mit `bd show`.

Was die Läufe nicht zeigen: einen Befund des Prüfers. In keinem der drei
Läufe fand er etwas; der Weg Befund → Korrektur ist in
`docs/beispiele/schichten/laeufe/schichten-2/` belegt.
