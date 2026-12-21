# Jeder Lauf liest das Profil beim Start, ohne `--profile` das Profil
# `default`; ki-dev legt je Rolle beim ersten Aufruf eine eigene Sitzung
# an.
#
# Agenten und Tests laufen im Container; ki-dev, Git und Beads bleiben
# auf dem Host.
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
  # Optional image = "<tag>". Vorrang: dieses image, sonst KI_DEV_AGENT_IMAGE,
  # sonst der Standard-Tag; der Start hält das Image für resume fest.
[container]

[worker]                        # setzt um; in history: Umsetzer
executor = "claude"
model = "haiku"                 # günstigstes Modell der CLI
effort = "low"

[review]                        # prüft, nur lesend
executor = "claude"
model = "haiku"                 # günstigstes Modell der CLI
effort = "low"

[[tests]]                       # Tests des Repos; der Ablauf ruft sie
name = "tests"
argv = ["python3", "tests.py"]
base_check = false              # Standard true; false, wenn der Auftrag
                                # die Prüfung erst grün machen soll

  # Optional [preflight] mit parallel = N (Vorgabe 1): höchstens N
  # Prüfungen laufen gleichzeitig. Das Profil sorgt dann für getrennte
  # Schreibziele (Caches, Berichte); ki-dev isoliert sie nicht.

  # Optional [[prepare]] mit argv = ["npm", "ci"]: Bau-Vorbereitung im
  # Container vor dem ersten Agentenaufruf. Verlangt [container], läuft
  # nur beim Start; resume wiederholt sie nicht.

  # Optional [ignored_files] mit source = "~/edv/werk/repo" und
  # paths = [".ki-dev"]: Git-ignorierte Repo-Parameter beim Start aus
  # source in den Bau kopieren; abweichende Ziele brechen ab.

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
#   `codex` (nicht mehr gewartet), `openai-http`, `manual`, `inbox` und
#   `mock`.
# - Jede Rolle des Ablaufs braucht einen Abschnitt; `materialize`
#   verlangt zusätzlich `[cut_review]` (Schnittprüfung, nur lesend,
#   eigene Sitzung). Fehlt er, hält der Start mit
#   `cut_review: required`, ohne `[review]` zu übernehmen.
# - `max_agent_calls` begrenzt die Agentenaufrufe des ganzen Laufs,
#   Wiederholungen nach leeren oder ungültigen Antworten eingeschlossen.
#   Ohne Angabe gilt der Standard 6 je Phase des Ablaufs; ein
#   Profilwert gilt für den ganzen Lauf. Grenzen je Aufruf (Zeit,
#   Kosten, Kontingent) haben Standardwerte.
