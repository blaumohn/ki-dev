# Continue in `app-work`. `history` shows who halted the run and why:
# `worker`, `review` or the test gate. You decide by changing the bead;
# here the test should check the new behaviour, so criterion 2 is
# rewritten.
#
# ```bash
ki-dev -f implement history version-fix  # why the run halts
bd update "$BEAD" --acceptance "1. is_newer('1.10.0', '1.9.0') is True
2. the second assert in test_version.py pins the old behaviour;
it becomes assert is_newer('1.10.0', '1.9.0'); no other test is added or changed
3. [error] not applicable: versions here are always well-formed"
ki-dev -f implement resume version-fix || true  # starts nothing, shows the beads diff
STAND=$(bd vc status --json | sed -n 's/.*"commit": "\(.*\)".*/\1/p')
ki-dev -f implement resume version-fix --accept-beads "$STAND" --answer '{"event":"correct"}'
# ```
#
# - If the beads state differs from the run base, `resume` starts no
#   agent, shows the diff and waits for you to confirm exactly this
#   state. The state is also in the output.
# - `resume` reads the changed bead again. The `correct` event sends
#   the run to `worker` to implement the decision; tests and `review`
#   then check the result against the changed criteria.
