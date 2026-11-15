# Every run reads the profile at start, without `--profile` the profile
# `default`; ki-dev creates a separate session for each role on its
# first call.
#
# The profile starts the CLIs in the current environment. The agent container
# applies its access policy; on the host, local CLI permissions apply.
# `write` alone does not approve all shell commands there.
#
# Optionally, an empty `[container]` table in the profile moves agents and
# tests into the container; ki-dev, Git and Beads still run on the host
# ([details, German](docs/ausfuehrer.de.md#agenten-im-container)). This table
# is unnecessary inside the container shell.
#
# Continue in `app-work`:
#
# ```bash
mkdir -p .ki-dev/profiles       # profiles in the starting directory
cat >.ki-dev/profiles/default.toml <<'EOF'
workdir = "."                   # agents' worktree, ki-dev starts here
access_profile = "write"        # the worker may write here

[worker]                        # implements; history: Umsetzer
executor = "codex"
model = "gpt-6-luna"            # cheapest model of the CLI
effort = "low"

[review]                        # reviews, read-only
executor = "claude"
model = "haiku"                 # cheapest model of the CLI
effort = "low"

[[tests]]                       # the repo's tests; the flow runs them
name = "test_version"
argv = ["python3", "test_version.py"]

[flow_limits]
changes_rounds = 2              # at most two correction rounds

[limits]
max_agent_calls = 10            # agent calls in the whole run

[finalization]                  # where an accepted result goes
target_workdir = "../app"       # target repo with branch main
target_ref = "refs/heads/main"
commit_message = "Tests green, review PASS"  # for every task
EOF
cat >.ki-dev/config.toml <<'EOF'  # no guidelines in the app repo
[guidelines]
sources = []
EOF
# ```
#
# - `executor` can be swapped per role; available are `codex`,
#   `claude`, `mock` and `manual`
#   ([executors](docs/ausfuehrer.de.md#executoren), German).
# - `max_agent_calls` limits the agent calls of the whole run,
#   including retries after empty or invalid answers (default 6).
#   Per-call limits (time, cost, quota) have
#   [defaults](docs/ausfuehrer.de.md#verbrauchsschutz) (German).
