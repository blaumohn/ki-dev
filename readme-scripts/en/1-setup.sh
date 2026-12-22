# Start in an empty directory. For `make setup` you need network access,
# Git ≥ 2.32, Python ≥ 3.12 with `venv` and `pip`, Bash, and Make, plus
# Go and a C compiler to build Beads; `make test` also needs `ps`
# (package `procps`). Beads is the task tracker ki-dev
# reads its tasks from; `bd` is its command-line tool.
#
# ```bash
git clone https://github.com/blaumohn/ki-dev.git ki-dev
cd ki-dev
make setup
export PATH="$PWD/.venv/bin:$PATH"
# ```
