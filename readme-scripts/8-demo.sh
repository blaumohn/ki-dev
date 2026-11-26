# Bleib im Klon. Die Demo startet den Ablauf `implement` mit
# vorgegebenen Antworten statt echter Agenten. Das Review fordert eine
# Korrektur an und akzeptiert die zweite Runde. ki-dev führt die Tests
# aus und übernimmt das Ergebnis nach `main`.
#
# ```bash
make demo
# ```
#
# Die Ausgabe endet mit `Laufverzeichnis: <Demo-Verzeichnis>/runs/demo`.
# Zwei Ebenen darüber liegt die Ergebnisdatei
# `<Demo-Verzeichnis>/ziel/MOCK.md` auf `main`.
# Für Läufe mit echten Agenten brauchst du Zugang zu einem Modell und
# eine installierte, angemeldete Agenten-CLI, also das
# Kommandozeilenprogramm eines Agenten wie Codex oder Claude Code;
# `make setup-agents` installiert Codex und Claude Code.
