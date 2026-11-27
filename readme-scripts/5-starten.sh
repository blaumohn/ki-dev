# Weiter in `app-work`. ki-dev ruft jetzt die Agenten auf; je nach
# Modell dauert das Sekunden bis Minuten. `start` ist der Standardbefehl
# und darf entfallen: `ki-dev -f implement start "$BEAD"` ist derselbe
# Aufruf.
#
# ```bash
ki-dev -f implement "$BEAD" --run-id version-fix  # Profil default
# ```
#
# Welcher Übergang auf eine Antwort folgt, legt `implement.toml` fest:
#
# | Antwort | Übergang in `implement` |
# |---|---|
# | `worker` fertig | Tests aus dem Profil ausführen; grün: `review` fragen; rot: Prüfbericht zurück an `worker`. |
# | `worker` mit offener Frage (`blocked`) | Halt für dich, auch wenn schon Dateien geändert sind; Tests und `review` laufen dann nicht. |
# | `review`: `fix` | Befund an `worker`; nach den zwei Korrekturrunden aus dem Profil Halt für dich. |
# | `review`: `PASS` | Abschluss-Commit per Fast-Forward nach `main`. |
# | `review`: `decision` | Für deine Entscheidung anhalten. |
#
# Die JSON-Ausgabe nennt den Zustand des Laufs. In der Aufnahme meldet
# der Umsetzer `blocked` und der Lauf wartet auf deine Entscheidung
# (`"awaiting_input"`). Sind nach einem `fix` des Prüfers die
# Korrekturrunden ausgeschöpft, eskaliert der Lauf
# (`"paused_interactive"`, Grund `escalation.changes_rounds_exhausted`).
# Schritt 5 zeigt, wie du den Haltgrund liest und in beiden Fällen fortsetzt.
