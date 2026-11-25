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
# | `worker` with an open question (`blocked`) | Halt for you ([Decide](#5-decide)), even if files were already changed; tests and `review` do not run then. |
# | `review`: `fix` | Send findings to `worker`; halt for you after the two correction rounds set in the profile. |
# | `review`: `PASS` | Fast-forward the final commit into `main`. |
# | `review`: `decision` | Halt for your decision. |
#
# The end state follows as JSON. A halt for you is expected; which
# part triggers it depends on the answers: `"awaiting_input"` after a
# `worker` question or a `review` `decision`, `"paused_interactive"`
# when the test gate or the round limit halts. `history` in
# [step 5](#5-decide) shows the reason; `main` stays unchanged
# ([halting and resuming](docs/ausfuehrer.de.md), German).
