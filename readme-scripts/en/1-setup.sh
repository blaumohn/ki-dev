# The first run needs network access and takes a few minutes to
# build Beads.
#
# The recorded live runs were executed in the agent container.
# This route needs Docker: after cloning, run
# `./scripts/agent-container build`, then `./scripts/agent-container shell`
# in `ki-dev`. Inside the container, continue with `make setup` in
# `/workspace`. The [container guide](docker/agent/README.md) also covers
# authentication.
#
# ```bash
git clone https://github.com/blaumohn/ki-dev.git ki-dev
cd ki-dev
make setup                          # venv with ki-dev and bd
export PATH="$PWD/.venv/bin:$PATH"  # ki-dev and bd for the steps below
# ```
