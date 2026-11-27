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
# `main`. To continue with real agents, follow the
# [walkthrough](docs/beispiele/README.en.md#walkthrough-with-real-agents).
