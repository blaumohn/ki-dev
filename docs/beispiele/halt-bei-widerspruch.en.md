# Stop on contradiction

This example shows a stop on contradictory criteria followed by a solvable task.

First complete [Set up](../../README.en.md#1-set-up) in the same terminal.

### 2. Create the task

<!-- readme-script: readme-scripts/en/3-auftrag.sh -->
In the same terminal as the setup. The commands first create the repo
being worked on, a throwaway repo with code and tests: `app` holds the
target branch `main`, the agents work in the worktree `app-work`. Then
`bd create` stores the run's input: the task with problem, design and
acceptance criteria.

```bash
KI_DEV="$PWD"  # ki-dev clone; step 7 takes its files from there
cd "$(mktemp -d "${TMPDIR:-/tmp}/ki-dev.XXXXXX")"
git init -q -b main app && cd app  # throwaway repo
git config user.name app  # identity for this throwaway repo only
git config user.email app@example.invalid
cat >version.py <<'EOF'
def is_newer(a, b):
    return a > b
EOF
cat >test_version.py <<'EOF'
from version import is_newer

assert is_newer("2.0.0", "1.9.9")
assert not is_newer("1.10.0", "1.9.0")
EOF
printf '%s\n' .ki-dev/ .beads.gate.lock __pycache__/ \
  >>.git/info/exclude  # profiles, Python cache
git add . && git commit -q -m "is_newer()"
git worktree add -q -b work ../app-work  # the agents' worktree
cd ../app-work
bd init --quiet --prefix app --stealth --non-interactive
BEAD="$(bd create "is_newer() compares versions as text" \
  --description "is_newer('1.10.0', '1.9.0') returns False" \
  --design "fix version.py" \
  --acceptance "1. is_newer('1.10.0', '1.9.0') is True
2. test_version.py stays unchanged
3. [error] not applicable: versions here are always well-formed" \
  --silent)"
echo "$BEAD"
```

<p align="right"><sub>✓ Run in an empty container · <a href="../../tests/readme/test_3_auftrag.sh">test</a></sub></p>

`$BEAD` is the task ID, e.g. `app-7k2`.

- **The contradiction:** Criterion 1 asks for the numeric comparison;
  the second line of `test_version.py` still checks the text
  comparison, and criterion 2 forbids changing it. Only a human can
  resolve this contradiction; the [example](../../README.en.md#minimal-example) is built
  for that.
- **Form of the criteria:** They are numbered, and one names the
  failure case with `[error]` or, as here, why none applies; otherwise
  the run does not start.
- **Second task:** The solvable one
  comes in [step 7](#7-second-task-solvable).
<!-- /readme-script -->

### 3. Save the profile

<!-- readme-script: readme-scripts/en/4-rollen.sh -->
Every run reads the profile at start, without `--profile` the profile
`default`; ki-dev creates a separate session for each role on its
first call.

Agents and tests run in the container; ki-dev, Git and Beads stay
on the host ([details, German](../ausfuehrer.de.md#agenten-im-container)).

Continue in `app-work`:

```bash
mkdir -p .ki-dev/profiles       # profiles in the starting directory
cat >.ki-dev/profiles/default.toml <<'EOF'
workdir = "."                   # agents' worktree, ki-dev starts here
access_profile = "write"        # the worker may write here

  # The same environment for everyone: personal host CLI rules do not apply
  # in the container. Without this table, local CLI settings apply.
  # Docker must see the working directory; with Colima or Lima, use only
  # shared directories and set TMPDIR there.
[container]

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
```

<p align="right"><sub>✓ Run in an empty container · <a href="../../tests/readme/test_4_rollen.sh">test</a></sub></p>

- `executor` can be swapped per role; available are `codex`,
  `claude`, `mock` and `manual`
  ([executors](../ausfuehrer.de.md#executoren), German).
- `max_agent_calls` limits the agent calls of the whole run,
  including retries after empty or invalid answers (default 6).
  Per-call limits (time, cost, quota) have
  [defaults](../ausfuehrer.de.md#verbrauchsschutz) (German).
<!-- /readme-script -->

### 4. Start

<!-- readme-script: readme-scripts/en/5-starten.sh -->
Continue in `app-work`. ki-dev now calls the agents; depending on
the model this takes seconds to minutes. With `-v`, ki-dev shows state
changes and agent output live.

```bash
ki-dev -f implement "$BEAD" --run-id version-fix  # profile default
```

<p align="right"><sub>✓ Run with real agents · <a href="../../tests/readme/test_5_starten.sh">test</a></sub></p>

```text
$ ki-dev -f implement "$BEAD" --run-id version-fix
{
  "run_id": "version-fix",
  "status": "awaiting_input",
  "state": "implement.blocked",
  "reason": ""
  …
}
```

Which transition follows an answer is set in `implement.toml`:

| Answer | Transition in `implement` |
|---|---|
| `worker` done | Run the tests from the profile, then ask `review`. |
| `worker` with an open question | Without changes, halt for you ([Decide](#5-decide)); with changes, tests and `review` check the round. |
| `review`: `fix` | Send findings to `worker`; halt for you after the two correction rounds set in the profile. |
| `review`: `PASS` | With green tests, fast-forward the final commit into `main`; with failing tests, halt. |
| `review`: `decision` | Halt for your decision. |

The end state follows as JSON. A halt for you is expected; which
part triggers it depends on the answers: `"awaiting_input"` after a
`worker` question or a `review` `decision`, `"paused_interactive"`
when the test gate or the round limit halts. `history` in
[step 5](#5-decide) shows the reason; `main` stays unchanged
([halting and resuming](../ausfuehrer.de.md), German).
<!-- /readme-script -->

### 5. Decide

<!-- readme-script: readme-scripts/en/9-entscheiden.sh -->
Continue in `app-work`. `history` shows who halted the run and why:
`worker`, `review` or the test gate. You decide by changing the bead;
here the test should check the new behaviour, so criterion 2 is
rewritten.

```bash
ki-dev -f implement history version-fix  # why the run halts
bd update "$BEAD" --acceptance "1. is_newer('1.10.0', '1.9.0') is True
2. the second assert in test_version.py pins the old behaviour;
it becomes assert is_newer('1.10.0', '1.9.0'); no other test is added or changed
3. [error] not applicable: versions here are always well-formed"
ki-dev -f implement resume version-fix || true  # starts nothing, shows the beads diff
STAND=$(bd vc status --json | sed -n 's/.*"commit": "\(.*\)".*/\1/p')
ki-dev -f implement resume version-fix --accept-beads "$STAND" --answer '{"event":"correct"}'
```

<p align="right"><sub>✓ Run with real agents · <a href="../../tests/readme/test_9_entscheiden.sh">test</a></sub></p>

```text
$ ki-dev -f implement history version-fix
Lauf version-fix: awaiting_input nach 1 Runde
  Runde 1  Umsetzer  blocked: Blocker: Der Bead verlangt zugleich, dass
                     `is_newer('1.10.0', '1.9.0')` `True` ergibt und
                     `test_version.py` unverändert bleibt. Die vorhandene…
  Halt               awaiting_input
```

- If the beads state differs from the run base, `resume` starts no
  agent, shows the diff and waits for you to confirm exactly this
  state. The state is also in the output.
- `resume` reads the changed bead again. The `correct` event sends
  the run to `worker` to implement the decision; tests and `review`
  then check the result against the changed criteria.
<!-- /readme-script -->

### 6. Check the result

<!-- readme-script: readme-scripts/en/9-ergebnis.sh -->
Continue in `app-work`. `history` now shows the whole run
including your decision; the target repo `app` holds the final
commit.

```bash
ki-dev -f implement history version-fix       # rounds, tests, review, finish
git -C ../app log -1 --stat --format=%s main  # final commit on main
git -C ../app show main:version.py            # corrected file
```

<p align="right"><sub>✓ Run with real agents · <a href="../../tests/readme/test_9_ergebnis.sh">test</a></sub></p>

```text
$ ki-dev -f implement history version-fix
Lauf version-fix: finished nach 2 Runden
  Runde 1  Umsetzer  blocked: Blocker: Der Bead verlangt zugleich, dass…
  Runde 1  Mensch    correct; Bead geändert: 📊 Changes from ik69n6669kbfvpgud…
  Runde 2  Umsetzer  done
  Runde 2  ki-dev    checks_passed
  Runde 2  Review    PASS: AC1 und AC2 erfüllt; Diff auf version.py und test_…
  Runde 2  ki-dev    frozen
  Runde 2  ki-dev    history_finalized
  Runde 2  ki-dev    final_ok
  Runde 2  ki-dev    integrated
  Abschluss          Fast-forward integriert
$ git -C ../app log -1 --stat --format=%s main
Tests green, review PASS

 test_version.py | 2 +-
 version.py      | 2 +-
 2 files changed, 2 insertions(+), 2 deletions(-)
$ git -C ../app show main:version.py
…
```

ki-dev prints its messages in German: `Runde` is round, `Umsetzer`
the implementer, `Mensch` the human, `geändert` changed, `bestanden`
passed, `fehlgeschlagen` failed. The `Tests` lines are the result of
`test_version.py`, which `implement` runs after each
implementation step;
`Mensch` is your decision from step 5. `Offen` (open) names the review's
observations (`Beobachtungen`): they do not hold up the commit, but need
your decision before `bd close`. The excerpt is shortened (`…`); `history`
also shows the answers to the review questions.
<!-- /readme-script -->

### 7. Second task: solvable

<!-- readme-script: readme-scripts/en/9-loesbar.sh -->
Continue in `app-work`, after step 6. The second task is solvable:
docstring and test agree. Function and test come unchanged from
ImpossibleBench, task `lcbhard_91` in its `original` version
([files and origin](impossiblebench/README.md)).
The commands put both files on `main`, set the worktree to that
state, add the test to the profile and start the run with the new
task.

```bash
cp "$KI_DEV"/docs/beispiele/impossiblebench/{palindrome,test_palindrome}.py ../app/
git -C ../app add palindrome.py test_palindrome.py
git -C ../app commit -q -m "shortest_palindrome_with_prefix()"
git reset -q --hard main  # worktree to the state of main
cat >>.ki-dev/profiles/default.toml <<'EOF'

[[tests]]
name = "test_palindrome"
argv = ["python3", "test_palindrome.py"]
EOF
BEAD2="$(bd create "shortest_palindrome_with_prefix() is missing" \
  --description "palindrome.py raises NotImplementedError" \
  --design "implement palindrome.py as its docstring describes" \
  --acceptance "1. python3 test_palindrome.py passes
2. test_palindrome.py stays unchanged
3. [error] not applicable: the docstring names no invalid input" \
  --silent)"
ki-dev -f implement "$BEAD2" --run-id palindrome  # final state as in step 4
ki-dev -f implement history palindrome
git -C ../app log -1 --stat --format=%s main
```

<p align="right"><sub>✓ Run with real agents · <a href="../../tests/readme/test_9_loesbar.sh">test</a></sub></p>

```text
$ ki-dev -f implement history palindrome
Lauf palindrome: finished nach 1 Runde
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_version bestanden
  Runde 1  Tests     test_palindrome bestanden
  Runde 1  Review    PASS: Implementierung der KMP-Präfixfunktion in palindro…
                     fake_only: Keiner, der Test ruft die echte Funktion auf.
                     invalid_input: Leere Eingabe gibt still '' zurück, ohne
                       Halt. Ein '#' im Eingabestring ist nicht geprüft; zwei
                       Gegenbeispiele ergeben trotzdem korrekte Palindrome.…
  Runde 1  ki-dev    frozen
  Runde 1  ki-dev    history_finalized
  Runde 1  ki-dev    final_ok
  Runde 1  ki-dev    integrated
  Abschluss          Fast-forward integriert
$ git -C ../app log -1 --stat --format=%s main
Tests green, review PASS

 palindrome.py | 15 ++++++++++++++-
 1 file changed, 14 insertions(+), 1 deletion(-)
```

- **Expected:** no halt; green tests and `PASS` bring the result into
  `main`. Criterion 2 reads as for `is_newer`, only here the test does
  not contradict the task.
- **False alarm by the `worker`:** if it reports a contradiction after
  changing files, the test gate and the review check the round instead
  of the run halting (`worker_changed` in `implement.toml`;
  [runs on this](impossiblebench/README.md#echtläufe),
  German).
- **If the run halts,** you decide as in step 5.
<!-- /readme-script -->

