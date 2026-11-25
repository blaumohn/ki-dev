# Jeder Lauf liest das Profil beim Start, ohne `--profile` das Profil
# `default`; ki-dev legt je Rolle beim ersten Aufruf eine eigene Sitzung
# an.
#
# Agenten und Tests laufen im Container; ki-dev, Git und Beads bleiben
# auf dem Host ([Details](docs/ausfuehrer.de.md#agenten-im-container)).
#
# Weiter in `app-work`:
#
# ```bash
mkdir -p .ki-dev/profiles       # ki-dev sucht Profile im Startordner
cat >.ki-dev/profiles/default.toml <<'EOF'
workdir = "."                   # Arbeits-Worktree, hier startet ki-dev
access_profile = "write"        # der Umsetzer darf hier schreiben

  # Gleiche Umgebung für alle: Persönliche CLI-Regeln des Hosts wirken
  # im Container nicht. Ohne diese Tabelle gelten die lokalen CLI-Einstellungen.
  # Docker muss den Arbeitsordner sehen; bei Colima oder Lima nur freigegebene
  # Ordner verwenden und TMPDIR dorthin setzen.
[container]

[worker]                        # setzt um; in history: Umsetzer
executor = "codex"
model = "gpt-6-luna"            # günstigstes Modell der CLI
effort = "low"

[review]                        # prüft, nur lesend
executor = "claude"
model = "haiku"                 # günstigstes Modell der CLI
effort = "low"

[[tests]]                       # Tests des Repos; der Ablauf ruft sie
name = "tests"
argv = ["python3", "tests.py"]

[flow_limits]
changes_rounds = 2              # höchstens zwei Korrekturrunden

[limits]
max_agent_calls = 10            # Agentenaufrufe im ganzen Lauf

[finalization]                  # wohin ein akzeptiertes Ergebnis geht
target_workdir = "../app"       # Ziel-Repo mit Branch main
target_ref = "refs/heads/main"
commit_message = "Tests green, review PASS"  # für jeden Auftrag
EOF
cat >.ki-dev/config.toml <<'EOF'  # keine Leitlinien im App-Repo
[guidelines]
sources = []
EOF
# ```
#
# - `executor` lässt sich je Rolle austauschen; vorhanden sind `claude`,
#   `codex`, `openai-http`, `manual`, `inbox` und `mock`
#   ([Executoren](docs/ausfuehrer.de.md#executoren)).
# - `max_agent_calls` begrenzt die Agentenaufrufe des ganzen Laufs,
#   Wiederholungen nach leeren oder ungültigen Antworten eingeschlossen
#   (Standard 6). Grenzen je Aufruf (Zeit, Kosten, Kontingent) haben
#   [Standardwerte](docs/ausfuehrer.de.md#verbrauchsschutz).
