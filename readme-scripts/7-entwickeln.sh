# Im Ordner `ki-dev` aus der [Einrichtung](#1-einrichten):
#
# ```bash
make test          # pytest und ruff
make spec-test     # Anforderungstests, rote Ergebnisse sind zulässig
make readme-check  # Docker-Prüfung; aktualisiert README und Vertiefung
# ```
#
# `make readme-live` startet selbst keinen Container. Für einen Echtlauf
# im vorbereiteten Agent-Container vom Host aus
# `./scripts/agent-container run make readme-live` aufrufen; in dessen Shell
# genügt `make readme-live`. Der Lauf benötigt angemeldete Agenten-CLIs und
# verbraucht Tokens.
