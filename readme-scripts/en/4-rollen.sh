# Every run reads the profile at start, without `--profile` the profile
# `default`; ki-dev creates a separate session for each role on its
# first call.
#
# Agents and tests run in the container; ki-dev, Git and Beads stay
# on the host.
#
# Continue in `app-work`:
#
# ```bash
mkdir -p .ki-dev/profiles       # profiles in the starting directory
cat >.ki-dev/profiles/default.toml <<'EOF'
workdir = "."                   # agents' worktree, ki-dev starts here
access_profile = "write"        # the worker may write here

  # The same environment for everyone: personal host CLI rules do not apply
  # in the container. Without this table, local CLI settings apply.
  # Docker must see the working directory; with Colima or Lima, use only
  # shared directories and set TMPDIR there.
  # Optional image = "<tag>". Precedence: this image, then KI_DEV_AGENT_IMAGE,
  # then the default tag; the start keeps the image for resume.
[container]

[worker]                        # implements; history: Umsetzer
executor = "claude"
model = "haiku"                 # cheapest model of the CLI
effort = "low"

[review]                        # reviews, read-only
executor = "claude"
model = "haiku"                 # cheapest model of the CLI
effort = "low"

[[tests]]                       # the repo's tests; the flow runs them
name = "tests"
argv = ["python3", "tests.py"]
base_check = false              # default true; false if the task
                                # is to turn the check green

  # Optional [preflight] with parallel = N (default 1): at most N
  # checks run at the same time. The profile then keeps write targets
  # apart (caches, reports); ki-dev does not isolate them.

  # Optional [[prepare]] with argv = ["npm", "ci"]: build preparation in
  # the container before the first agent call. Requires [container], runs
  # only at start; resume does not repeat it.

  # Optional [ignored_files] with source = "~/edv/werk/repo" and
  # paths = [".ki-dev"]: copy Git-ignored repo parameters from source
  # into the build at start; differing targets abort.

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
# - `executor` can be swapped per role; available are `claude`,
#   `codex` (no longer maintained), `openai-http`, `manual`, `inbox`
#   and `mock`.
# - Every role of the flow needs a section; `materialize` additionally
#   requires `[cut_review]` (review of the cut, read-only, its own
#   session). Without it the start halts with `cut_review: required`
#   and does not take over `[review]`.
# - `max_agent_calls` limits the agent calls of the whole run,
#   including retries after empty or invalid answers. Without a value
#   the default is 6 per phase of the flow; a value in the profile
#   applies to the whole run. Per-call limits (time, cost, quota) have
#   defaults.
