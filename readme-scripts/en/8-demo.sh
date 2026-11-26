# Stay in the clone. The demo runs the `implement` workflow with
# scripted answers instead of real agents. The review requests a
# correction and accepts the second round. ki-dev runs the tests and
# integrates the result into `main`.
#
# ```bash
make demo
# ```
#
# The output ends with `Laufverzeichnis: <demo directory>/runs/demo`.
# Two levels up, the result file `<demo directory>/ziel/MOCK.md` is on
# `main`.
# To run with real agents, you need access to a model and an installed,
# signed-in agent CLI, the command-line program of an agent such as
# Codex or Claude Code; `make setup-agents` installs Codex and Claude
# Code.
