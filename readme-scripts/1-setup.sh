# Der erste Lauf braucht Netz und wegen des Beads-Baus einige Minuten.
#
# Die gespeicherten Echtläufe wurden im Agent-Container ausgeführt.
# Für diesen Weg brauchst du Docker: nach dem Klonen in `ki-dev`
# zuerst `./scripts/agent-container build`, dann
# `./scripts/agent-container shell` aufrufen. Dort in `/workspace`
# mit `make setup` fortfahren. Die
# [Container-Anleitung](docker/agent/README.md) beschreibt auch die Anmeldung.
#
# ```bash
git clone https://github.com/blaumohn/ki-dev.git ki-dev
cd ki-dev
make setup                          # venv mit ki-dev und bd
export PATH="$PWD/.venv/bin:$PATH"  # ki-dev und bd im PATH
# ```
