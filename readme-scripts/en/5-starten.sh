# Continue in `app-work`. ki-dev now calls the agents; depending on
# the model this takes seconds to minutes. `start` is the default
# command and may be omitted: `ki-dev -f implement start "$BEAD"` is the
# same call.
#
# ```bash
ki-dev -f implement "$BEAD" --run-id version-fix  # profile default
# ```
#
# Which transition follows an answer is set in `implement.toml`:
#
# | Answer | Transition in `implement` |
# |---|---|
# | `worker` done | Run the tests from the profile; green: ask `review`; red: check report back to `worker`. |
# | `worker` with an open question (`blocked`) | Halt for you, even if files were already changed; tests and `review` do not run then. |
# | `review`: `fix` | Send findings to `worker`; halt for you after the two correction rounds set in the profile. |
# | `review`: `PASS` | Fast-forward the final commit into `main`. |
# | `review`: `decision` | Halt for your decision. |
#
# The JSON output shows the run state. In the recording, the worker
# reports `blocked` and the run waits for your decision
# (`"awaiting_input"`). If a reviewer asks for a `fix` after the
# correction rounds are used up, the run escalates
# (`"paused_interactive"`, reason `escalation.changes_rounds_exhausted`).
# Step 5 shows how to read the halt reason and resume in both cases.
