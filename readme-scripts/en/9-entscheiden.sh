# Continue in `app-work`. Use `ki-dev -f implement history version-fix`
# to read the halt reason. After `blocked` you can decide immediately.
# If a reviewer's `fix` triggered an escalation after the correction
# rounds ran out, release the halt first with
# `ki-dev -f implement resume version-fix --answer '{"event":"answer"}'`.
# The run then waits for your decision. For other halts,
# `ki-dev -f implement status version-fix` shows how to resume.
#
# The block below applies the decision from the recording: the test
# should check the new behaviour, so criterion 2 is rewritten and the
# run resumes with `correct`. Run the block if you allow this change
# and the run is waiting for your decision.
#
# ```bash
ki-dev -f implement history version-fix  # why the run halts
bd update "$BEAD" --acceptance "1. is_newer('1.10.0', '1.9.0') is True
2. the second assert in tests.py pins the old behaviour;
it becomes assert is_newer('1.10.0', '1.9.0'); no other test is added or changed
3. [error] not applicable: versions here are always well-formed"
ki-dev -f implement resume version-fix || true  # starts nothing, shows the beads diff
STAND=$(bd vc status --json | sed -n 's/.*"commit": "\(.*\)".*/\1/p')
ki-dev -f implement resume version-fix --accept-beads "$STAND" --answer '{"event":"correct","decision_text":"criterion 2 rewritten: the test checks the new behaviour"}'
# ```
#
# - If the beads state differs from the run base, `resume` starts no
#   agent, shows the diff and waits for you to confirm exactly this
#   state. The state is also in the output.
# - `resume` reads the changed bead again. The `correct` event sends
#   the run to `worker`; the handoff quotes the `decision_text` as the
#   human decision. What holds permanently is in the criteria; tests
#   and `review` then check the result against them.
