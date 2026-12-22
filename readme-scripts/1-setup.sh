# Beginne in einem leeren Verzeichnis. Für `make setup` brauchst du
# Netz, Git ≥ 2.32, Python ≥ 3.12 mit `venv` und `pip`, Bash und Make
# sowie Go und einen C-Compiler für den Bau von Beads; `make test`
# braucht zusätzlich `ps` (Paket `procps`). Beads ist die
# Aufgabenverwaltung, aus der ki-dev seine Aufträge liest; `bd` ist ihr
# Kommandozeilenbefehl.
#
# ```bash
git clone https://github.com/blaumohn/ki-dev.git ki-dev
cd ki-dev
make setup
export PATH="$PWD/.venv/bin:$PATH"
# ```
