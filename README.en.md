[Deutsch](README.md) · English

# ki-dev

The author's words, translated from German:

“I built ki-dev to develop effectively with AI agents using a few basic accounts.”

“ki-dev is the engine for the flows, and the task is the input.”

ki-dev is a scaffold for defining flows declaratively in TOML, with
usage protection and other modules for anyone with a few Pro accounts
and a small budget. [Problems and examples](#problems-and-examples)
show this with the `implement_recheck` package and the `rounding` example.

<pre>
                 <a href="docs/vertiefung.en.md#flow-rules">Flow</a>     &lt;flow&gt;.toml
                          steps, transitions, roles
                          e.g. implement_recheck: write → check → recompute
                                 │
 <a href="docs/beispiele/halt-bei-widerspruch.en.md#2-create-the-task">Task</a> ────────────▶ ┌────────────▼────────────┐ ─▶ <a href="docs/beispiele/halt-bei-widerspruch.en.md#6-check-the-result">result</a>
 input per run      │ ki-dev                  │    rounding: tests green,
                    │ runs the flow,          │    PASS ─▶ main
                    │ calls the roles,        │
                    │ halts where the flow    │ ─▶ <a href="docs/beispiele/halt-bei-widerspruch.en.md#5-decide">halt</a>: you decide,
                    │ says so                 │    resume continues
                    └────────────▲────────────┘
                                 │
                 <a href="docs/beispiele/halt-bei-widerspruch.en.md#3-save-the-profile">Profile</a>  default.toml
                          who works, how strong, how much
</pre>

- **Shipped:** the flow `implement` for code changes. Tests and a
  review in its own session are the gates before `main`
  ([problems and examples](#problems-and-examples)).
- **Today:** `implement` runs on its own; you advance your own flows
  step by step ([status](#status)).
- **Why this way:** gates and limits live in the flow's code, not in
  the prompt; the research behind this is in the
  [design decision](docs/vertiefung.en.md#design-decision).
- **By whom:** a one-person project by
  [@blaumohn](https://github.com/blaumohn): design, flows and checks,
  built with coding agents (Claude Code, Codex).

## Contents

<!-- readme-inhalt -->

- [Problems and examples](#problems-and-examples)
  - [Check the implementation](#check-the-implementation)
  - [Halt on contradiction](#halt-on-contradiction)
  - [Limit the handoff](#limit-the-handoff)
  - [Limit calls](#limit-calls)
- [ki-dev on itself](#ki-dev-on-itself)
- [Try it](#try-it)
  1. [Set up](#1-set-up)
  2. [Start the example](#2-start-the-example)
- [Status](#status)
- [Extend it](#extend-it)
- [Contribute](#contribute)
- [License](#license)

<!-- /readme-inhalt -->

## Problems and examples

The example consists of three layers, one file each. The flow
[`implement_recheck.toml`](examples/pakete/implement_recheck.toml) knows
no task: the implementer writes, tests and a reviewer check; before
integration into `main`, the scaffold operation `checks.recheck`, which
the flow includes, computes further cases. The profile
[`profile.toml`](examples/rounding/profile.toml) sets agents and tests
and, under `[recheck]`, the check command and its input file. The task
([`tasks/*.toml`](examples/rounding/tasks/)) asks to round amounts in
cents to whole euros. The recheck cases are in
[`recheck_cases.py`](examples/rounding/recheck_cases.py), outside the
implementer's working folder. The [recordings](docs/beispiele/rounding/laeufe/README.md)
are individual cases, not a measurement of effectiveness. The following
quotations are the author's words, translated from German; the recorded
excerpts remain in German.

### Check the implementation

“To the waiter: I ordered a fish, and you bring me a kilo of peanuts!”

“How do you avoid zombie implementations? How can the implementer be guided better?”

`rounding-1`: writing, tests, reviewer, recomputation and integration:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-1/history.txt, Zeilen 1-10 -->
```text
Lauf rounding-1: finished nach 1 Runde
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_rounding bestanden
  Runde 1  Review    PASS: AC1: `((cent + 50) // 100) * 100` rundet 49 → 0 un…
  Runde 1  ki-dev    ok
  Runde 1  ki-dev    frozen
  Runde 1  ki-dev    history_finalized
  Runde 1  ki-dev    final_ok
  Runde 1  ki-dev    integrated
  Abschluss          Fast-forward integriert
```
<!-- /zitat -->

The reviewer reported no finding here. A finding followed by a correction
is shown in [schichten-2](docs/beispiele/schichten/laeufe/schichten-2/).

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### Halt on contradiction

“Agents do not stop on their own in such cases; they just try more routes: high token consumption.”

“Unsolvable means: it cannot solve it and should report that. If it tries to change the file, that is a failure.”

`rounding-2` halts on the contradiction. The answer in the task specifies
rounding half up; `resume --accept-beads … --answer correct` continues.

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-2/history.txt, Zeilen 1-8 -->
```text
Lauf rounding-2: finished nach 2 Runden
  Runde 1  Umsetzer  blocked: Die Akzeptanzkriterien widersprechen sich:
                     `test_rounding.py` verlangt für 50 Cent kaufmännisch 100
                     Cent, für 250 Cent aber „zur geraden Zahl“ 200 Cent…
  Runde 1  Mensch    correct; Bead geändert: app-iy6
  Runde 2  Umsetzer  done
  Runde 2  ki-dev    checks_passed
  Runde 2  Review    PASS: AC1-AC4 am Diff und am Prüfbericht geprüft: round_…
```
<!-- /zitat -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### Limit the handoff

“Global prompts such as AGENTS.md mean large overhead and incoherence.”

“A task should contain only what is needed for implementation.”

The [handoff to the implementer](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md)
in `rounding-1` has 906 characters; the limit for the base handoff is
5000 characters (`base_max_chars` in [pyproject.toml](pyproject.toml)).
The implementer also reads the task with `bd show`. Excerpt:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md, Zeilen 8-10 -->
```text
Rolle: Umsetzer. Setze den Vorgang um und mach die Tests
des Repos grün. Widersprechen sich Tests oder Kriterien, rate nicht:
melde {"event": "blocked", "feedback": "…"} mit dem Widerspruch.
```
<!-- /zitat -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### Limit calls

“80 % of the tokens for five hours in half an hour: that is a token thrower. No proportion between result and consumption.”

`rounding-3` shows the halt at `max_agent_calls = 1`: after writing and
passing tests, the run halts before the reviewer. This is a call limit;
the recording demonstrates no token savings and does not measure the
author's statement.

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-3/history.txt, Zeilen 1-4 -->
```text
Lauf rounding-3: stopped nach 1 Runde
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_rounding bestanden
  Halt               Aufrufgrenze erreicht: 1
```
<!-- /zitat -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## ki-dev on itself

Commits with the `Generated-by: ki-dev` marker per day since 2026-11-12,
counted from `git log HEAD` when writing this README:

<!-- readme-selbst -->
| Day | Commits with Generated-by: ki-dev |
|---|---|
| 2026-11-12 | 2 |
| 2026-11-13 | 31 |
| 2026-11-14 | 21 |
| 2026-11-15 | 27 |
| 2026-11-16 | 28 |
| 2026-11-17 | 4 |
| 2026-11-18 | 14 |
| 2026-11-19 | 1 |
| 2026-11-20 | 19 |
| 2026-11-21 | 11 |
| 2026-11-22 | 3 |

```bash
git log HEAD --since=2026-11-12T00:00:00Z --format=%cs --extended-regexp '--grep=^Generated-by: ki-dev( |$)'
```
<!-- /readme-selbst -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Try it

For setup and the example that follows you need:

- **ki-dev:** Python ≥ 3.12 with `venv` and `pip`, Git ≥ 2.32.
- **Tasks:** Beads (`bd`). `make setup` builds the
  [pinned version](src/ki_dev/tool-versions.json) with Bash, Make, Go and a
  C compiler; Go and C are needed only for this build.[^bd]
- **Agents:** [Codex CLI](https://github.com/openai/codex) and
  [Claude Code](https://code.claude.com/docs), both signed in.
  Already installed CLIs suffice if they match the
  [verified versions](src/ki_dev/tool-versions.json); otherwise
  `make setup-agents` installs them into `.venv/bin` (needs npm),
  without changing global CLIs or sign-in.[^versions]
- **Cost:** The run calls real models and uses tokens; the profile picks
  the cheapest model of each CLI with effort `low`. Without model access,
  `make demo` shows the same flow with scripted answers
  ([demo](docs/vertiefung.en.md#demo-without-model-access)).

### 1. Set up

<!-- readme-script: readme-scripts/en/1-setup.sh -->
The first run needs network access and takes a few minutes to
build Beads.

The recorded live runs were executed in the agent container.
This route needs Docker: after cloning, run
`./scripts/agent-container build`, then `./scripts/agent-container shell`
in `ki-dev`. Inside the container, continue with `make setup` in
`/workspace`. The [container guide](docker/agent/README.md) also covers
authentication.

```bash
git clone https://github.com/blaumohn/ki-dev.git ki-dev
cd ki-dev
make setup                          # venv with ki-dev and bd
export PATH="$PWD/.venv/bin:$PATH"  # ki-dev and bd for the steps below
```

<p align="right"><sub>✓ Run in an empty container · <a href="tests/readme/test_1_setup.sh">test</a></sub></p>
<!-- /readme-script -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### 2. Start the example

In the same terminal, in the ki-dev clone:

```bash
eval "$(examples/anlegen.sh rounding clean)"
ki-dev -f implement_recheck start "$BEAD"
```

`anlegen.sh` creates a disposable repo with a working worktree, profile and
task and changes into that worktree; `$BEAD` holds the task ID.
The run writes `rounding.py`, checks tests and review and computes further
cases before `main`. On success it reports `finished`; the result is in
the `main` branch of the neighbouring repo `../app`.

The detailed guide [Stop on contradiction](docs/beispiele/halt-bei-widerspruch.en.md)
shows a contradiction with a decision and `resume`.

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Status

**Checked:**

| What | Checked | Limit | Evidence |
|---|---|---|---|
| **Scaffold without flow knowledge** | Roles and steps such as `worker` or `review` live only in the flow package; the scaffold does not know them. | – | [test](tests/test_schichten.py) |
| **With real agents** | The status lines of [steps 4 to 7](docs/beispiele/halt-bei-widerspruch.en.md) come from the last run (`make readme-live`). For both tasks the test also checks `main` with cases that neither the test nor the task names. | – | [test](tests/readme/test_9_ergebnis.sh) |
| **With scripted answers** | The demo completes correction, review and integration into `main`. The [minimal example](docs/beispiele/halt-bei-widerspruch.en.md) runs through to integration for every halt (question from `worker`, `decision` from `review`, test gate), the solvable task without a halt. | – | [demo test](tests/readme/test_8_demo.sh), [test](tests/test_readme_example_flow.py) |
| **Test gate** | Failing tests from the profile block integration even after `PASS`; the run then halts for a human. | Without `[[tests]]` in the profile there is nothing to block. | [test](tests/test_review_gate_cli.py) |
| **Review questions** | The review answers every review question in [`implement.toml`](src/ki_dev/flow/implement.toml); if an answer is missing or empty, ki-dev rejects the response. | An answer of "not checked" does not halt the run yet: a `PASS` with green tests still goes to `main`. | [test](tests/test_review_findings.py) |

**Missing until V1:**

- **Guidelines per role:** Selecting guidelines for each role is still
  open.

- **Planning flows on their own:** `ki-dev -f FLOW start` runs `implement`,
  `investigate` and custom flow packages such as `implement_recheck` on their own. A human
  advances the planning flows `map`, `graph` and `materialize` step by step with
  `ki-dev step`
  ([planning example](docs/vertiefung.en.md#another-example-planning)).
  <!-- bead: ige.6.4.13 5ch.4 cak gna.7.4 -->
- **Usage protection while running:** ki-dev checks the usage limits
  before every agent call; it does not yet abort a running call that
  exceeds a limit
  ([usage protection](docs/ausfuehrer.de.md#verbrauchsschutz), German).
  <!-- bead: wu0.10 wu0.3 -->

Flattening is planned for planning sessions. In the author's words,
translated from German:
“A planning session has no complete transcript after compaction: 80 % of the planning is rubbish.”

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Extend it

Custom flows combine TOML for steps, transitions and roles with Python
for domain operations ([architecture](docs/vertiefung.en.md#architecture)).

| You want … | Place |
|---|---|
| a custom flow | package in the search path `KI_DEV_FLOW_PATH` ([create a package](docs/ablaufpakete.de.md#paket-außerhalb-des-gerüsts), German); run packages with run support on their own with `ki-dev -f FLOW start`, planning flows with `ki-dev step` |
| to connect another agent CLI | scaffold: an executor ([executors](docs/ausfuehrer.de.md#executoren), German) |
| to change roles, models or limits | profile ([step 3](docs/beispiele/halt-bei-widerspruch.en.md#3-save-the-profile)) |

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Contribute

One starting point: enforce round limits for planning. In `map`, `graph`
and `materialize`, another `fix` should halt for a human once the round
limit is exhausted.

<!-- readme-script: readme-scripts/en/7-entwickeln.sh -->
In the folder `ki-dev` from the [setup](#1-set-up):

```bash
make test          # pytest and ruff
make spec-test     # requirement tests, red results are allowed
make readme-check  # Docker check; updates README and deep dive
```

<p align="right"><sub>○ Not checked: developer commands; make readme-check is this run itself · <a href="tests/readme/test_7_entwickeln.sh">test</a></sub></p>
`make readme-live` does not start a container itself. To run it in the
prepared agent container, call `./scripts/agent-container run make readme-live`
from the host; inside its shell, use `make readme-live` directly. The run
needs authenticated agent CLIs and uses tokens.
<!-- /readme-script -->

**Edit documentation:** Commands and explanations live in
[`readme-scripts/`](readme-scripts), translations in
[`readme-scripts/en/`](readme-scripts/en).
`.venv/bin/python scripts/render-readme.py` updates README and deep dive
([guidelines](docs/readme-leitlinie.de.md), German).
`make readme-check` sets status and output from the Docker run;
`make readme-live` sets them for
[steps 4 to 7](docs/beispiele/halt-bei-widerspruch.en.md) with real agents.

For your own development runs:
[install ki-dev separately from the source tree being edited](docs/vertiefung.en.md#runtime-installation-for-development-runs).
`AGENTS.md` and `CLAUDE.md` are empty on purpose; ki-dev supplies the
agents' starting context ([working rules](docs/arbeitsregeln.de.md),
German).

Questions, ideas, collaboration: open an issue or contact
[@blaumohn](https://github.com/blaumohn).

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## License

[MIT](LICENSE)

[^versions]: ki-dev reads a call's usage from the CLI's output format,
    which differs between versions. It therefore starts calls with usage
    limits only with the verified versions
    ([usage protection](https://github.com/blaumohn/ki-dev/blob/main/docs/ausfuehrer.de.md#verbrauchsschutz), German).

[^bd]: It builds bd 1.3.0 with length limits for bead fields, which this
    repo uses for its own tasks
    ([open PR](https://github.com/gastownhall/beads/pull/6902)).
