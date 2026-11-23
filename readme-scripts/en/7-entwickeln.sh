# In the folder `ki-dev` from the [setup](#1-set-up):
#
# ```bash
make test          # pytest and ruff
make spec-test     # requirement tests, red results are allowed
make readme-check  # Docker check; updates README and deep dive
# ```
#
# `make readme-live` does not start a container itself. To run it in the
# prepared agent container, call `./scripts/agent-container run make readme-live`
# from the host; inside its shell, use `make readme-live` directly. The run
# needs authenticated agent CLIs and uses tokens.
