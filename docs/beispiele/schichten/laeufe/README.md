# Aufgenommene Läufe des Beispiels schichten

Einzelfälle, keine Messung. Jeder Lauf, der gestartet wurde, steht hier,
auch einer ohne Befund. Alle Läufe am 2026-11-18 mit dem Paket
`schichten.toml` (heute unter `workflows/schichten/`; ki-dev 21e9f34) und dem Profil aus
`examples/schichten/profil.toml`; Wegwerf-Repo je Lauf mit
`examples/anlegen.sh schichten`.

| Lauf | Modelle | Befund des Prüfers | Runden | Halt | Nachprüfung | Aufrufe |
|---|---|---|---|---|---|---|
| [schichten-1](schichten-1/) | Umsetzer codex gpt-6-luna low; Prüfer claude sonnet low | keiner | 2 | ja: Umsetzer meldete `blocked` (las den Vorlagensatz „Änderungen außerhalb von description/design“ als Verbot, `slug.py` zu ändern); Antwort (vom Verwalter-Agenten an Stelle des Menschen; `history` nennt die Zeile „Mensch“): Notiz im Vorgang, `correct` | 49 von 49 | 3 |
| [schichten-2](schichten-2/) | wie oben | Regel 2 verletzt: „Müller“ mit zerlegtem ü ergab `muller` statt `mueller`; Korrektur, dann PASS | 2 | nein | 49 von 49 | 4 |
| [schichten-3](schichten-3/) | wie oben | keiner (PASS in Runde 1, Beobachtungen zu ø und æ) | 1 | nein | 49 von 49 | 2 |

Je Lauf liegen im Ordner: `history.txt` (Ausgabe von
`ki-dev -f schichten history`), `events.jsonl` (Ereignisprotokoll),
`nachpruefung.txt` (49 Fälle, die kein Agent sah, auf `main` des
Wegwerf-Repos), `profil.toml` und `lauf.txt` (Datum, Commit, Modelle,
Ablauf in einem Satz).

Was die Läufe nicht zeigen: In keinem Lauf ging ein Verstoß bis `main`
durch; die Nachprüfung fand in allen drei nichts. Ob ein Prüfer einen
Verstoß übersieht, zeigen erst mehr Läufe. In schichten-3 legte der
Umsetzer zusätzlich `test_slug_contract.py` an; der Vorgang verbietet
das nicht.
