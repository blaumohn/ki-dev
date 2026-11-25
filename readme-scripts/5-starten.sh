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
# | `worker` mit offener Frage (`blocked`) | Halt für dich ([Entscheiden](#5-entscheiden)), auch wenn schon Dateien geändert sind; Tests und `review` laufen dann nicht. |
# | `review`: `fix` | Befund an `worker`; nach den zwei Korrekturrunden aus dem Profil Halt für dich. |
# | `review`: `PASS` | Abschluss-Commit per Fast-Forward nach `main`. |
# | `review`: `decision` | Für deine Entscheidung anhalten. |
#
# Am Ende steht der Endzustand als JSON. Erwartet ist ein Halt für dich;
# wer ihn auslöst, hängt von den Antworten ab: `"awaiting_input"`
# nach einer Frage des `worker` oder `decision` des `review`,
# `"paused_interactive"`, wenn Test-Tor oder Rundengrenze halten. Den
# Grund zeigt `history` in [Schritt 5](#5-entscheiden); `main` bleibt
# unverändert ([Halt und Fortsetzen](docs/ausfuehrer.de.md)).
