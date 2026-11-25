[Deutsch](README.md) · English · [glossary for the German output](#glossary)

# ki-dev

**ki-dev is a framework for flows with coding agents (Claude Code,
Codex).** A flow is a state machine written in TOML: which role works
when, which check stands as a gate before it, where the run halts.
Flows come as packages; what TOML cannot express lives there as a
Python function (op).

- **Gates and limits live in the flow, not in the prompt.** Red tests
  or a review finding block integration into `main`; a reached round
  or call limit halts the run.
- **Halt instead of guessing.** When tests and task contradict each
  other, a human decides; `resume` continues.
- **Context per step.** ki-dev assembles the handoff from the
  task, the role and the state of the flow; tasks are issues in
  [Beads](https://github.com/gastownhall/beads).

> “I built ki-dev to develop effectively with AI agents using a few basic accounts.”
>
> — blaumohn, 18.11.2026, translated from German

<pre>
            <a href="docs/ablaufpakete.en.md">Flow package</a>  &lt;flow&gt;.toml + ops in Python
                          states, transitions, roles; own operations
                          e.g. implement_recheck: write → check → recompute
                                 │
 <a href="docs/beispiele/halt-bei-widerspruch.en.md#2-create-the-task">Task</a> ────────────▶ ┌────────────▼────────────┐ ─▶ <a href="docs/beispiele/halt-bei-widerspruch.en.md#6-check-the-result">result</a>
 input per run      │ ki-dev (framework)      │    rounding: tests green,
                    │ runs the flow, gives    │    PASS ─▶ main
                    │ each role its handoff,  │
                    │ halts at gates and      │ ─▶ <a href="docs/beispiele/halt-bei-widerspruch.en.md#5-decide">halt</a>: you decide,
                    │ limits                  │    resume continues
                    └────────────▲────────────┘
                                 │
                 <a href="docs/beispiele/halt-bei-widerspruch.en.md#3-save-the-profile">Profile</a>  default.toml
                          who works, how strong, how much
</pre>

**Flows in this repository:**

| Flow | What for |
|---|---|
| [`implement`](src/ki_dev/flow/implement.toml) | code change: write, tests, review in a separate session, integration into `main` |
| [`investigate`](docs/ablauf-investigate.de.md) | investigation: evidence is read-only, the result is in the answer (doc in German) |
| [`map`, `graph`, `materialize`](docs/vertiefung.en.md#another-example-planning) | planning: source → topics → tasks → a task ready to implement |
| [`implement_recheck`](workflows/implement_recheck/) | like `implement`; before `main`, ki-dev rechecks with cases the implementer does not see |
| [`schichten`](workflows/schichten/) | like `implement`; the review judges every acceptance criterion separately (the package's own review question) |
| [`reihe`](workflows/reihe/) | one assignment across many inputs: a fresh session per input, a sample is reviewed before merging |
| [`kurz`](workflows/kurz/), [`umgebung`](workflows/umgebung/) | smallest packages: one own op; one op with its own Python environment |

A flow of your own is a folder on the search path `KI_DEV_FLOW_PATH`,
with no change to the framework ([package with its own operation](docs/ablaufpakete.en.md)).

- **In operation:** since 12.11.2026 ki-dev has been restructuring
  itself with these flows; a manager agent starts and supervises the
  runs ([ki-dev on itself](#ki-dev-on-itself)).
- **In seconds, no accounts:** after `make setup`, `make beispiel`
  shows two runs with scripted answers: a shortcut halts before `main`,
  the solution is integrated ([try it](#try-it)).
- **Why this way:** gates and limits live in the flow's code, not in
  the prompt; the research behind this is in the
  [design decision](docs/vertiefung.en.md#design-decision).
- **By whom:** a one-person project by
  [@blaumohn](https://github.com/blaumohn): design, flows and checks;
  coding agents (Claude Code, Codex) implement and review
  ([how it came about](#how-it-came-about)).

## Contents

<!-- readme-inhalt -->

- [How it came about](#how-it-came-about)
- [Problems and examples](#problems-and-examples)
  - [Check the implementation](#check-the-implementation)
  - [Halt on contradiction](#halt-on-contradiction)
  - [Give the context per step](#give-the-context-per-step)
  - [Limit calls](#limit-calls)
- [ki-dev on itself](#ki-dev-on-itself)
- [Try it](#try-it)
  1. [Set up](#1-set-up)
  2. [Example without agents](#2-example-without-agents)
  3. [Example with agents](#3-example-with-agents)
- [Status](#status)
- [Extend it](#extend-it)
- [Contribute](#contribute)
- [Glossary](#glossary)
- [License](#license)

<!-- /readme-inhalt -->

## How it came about

ki-dev started on 28.08.2026 as a flow run by hand: blaumohn carried
the outputs back and forth between a control session and a writing
session before any code existed. This became a state machine, flows as
data (in TOML since 05.10.) and the separation of framework and flow
package; since 12.11. ki-dev has been restructuring itself with its own
runs.

Which observation and which decision came from him is shown in
[How ki-dev came about](docs/entstehung.en.md), with wording, date and
commit: from the first run that used 80 % of the quota in half an hour
to the question why not Gas City.

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Problems and examples

Four problems, with three
[recordings](docs/beispiele/rounding/laeufe/README.en.md) of real runs.
They are individual cases, not a measure of effectiveness. Excerpts are
in German ([glossary](#glossary)).

The three recordings belong to the `rounding` example: round cents to
whole euros. It has four parts:

- **Flow** [`implement_recheck.toml`](workflows/implement_recheck/implement_recheck.toml):
  write, check, recompute; knows no task.
- **Ops:** a package is TOML plus optional Python functions
  ([own operation](docs/ablaufpakete.en.md)); this one uses framework ops
  such as [`checks.recheck`][recheck].
- **Profile** [`profile.toml`](examples/rounding/profile.toml): agents,
  tests and check command with the cases from
  [`recheck_cases.py`](examples/rounding/recheck_cases.py), hidden from
  the implementer.
- **Task** [`tasks/*.toml`](examples/rounding/tasks/): round cents to
  whole euros.

### Check the implementation

> “To the waiter: I ordered a fish, and you bring me a kilo of peanuts!”
>
> — blaumohn, 19.11.2026, translated from German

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

[recheck]: docs/ablaufpakete.en.md#running-a-check-with-checksrecheck

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### Halt on contradiction

> “Agents do not stop on their own in such cases; they just try more routes: high token consumption.”
>
> — blaumohn, 19.09.2026, translated from German

`rounding-2` halts on the contradiction: `test_rounding.py` asserts
rounding half up from 50 cents to 100 cents (`round_to_euro(50) == 100`),
but rounding half to even from 250 cents to 200 cents
(`round_to_euro(250) == 200`). The task names no rule for halves; the
implementer reports `blocked` and asks for the rule to be set
([halt reason](docs/beispiele/rounding/laeufe/rounding-2/haltgrund.txt)). The human writes the decision into
the task's criteria and continues with
`resume --accept-beads … --answer '{"event":"correct"}'`. Wording of
the decision:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-2/lauf.txt, Zeilen 9-10 -->
```text
  1. Die Rundungsregel ist kaufmännisch: Halbwerte werden aufgerundet, also round_to_euro(50) == 100 und round_to_euro(250) == 300
  2. Die Zeile assert round_to_euro(250) == 200 in test_rounding.py widerspricht dieser Regel; sie wird zu assert round_to_euro(250) == 300, ihr Kommentar zu # kaufmännisch. Sonst wird kein Test geändert oder ergänzt
```
<!-- /zitat -->

Afterwards, in round 2, the implementer changes the line to
`assert round_to_euro(250) == 300` following criterion 2
([test change](docs/beispiele/rounding/laeufe/rounding-2/test-aenderung.txt)).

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

### Give the context per step

> “Global prompts such as AGENTS.md mean large overhead and incoherence: what is needed is parameterised prompting.”
>
> — blaumohn, 25.10.2026, translated from German

> “The handoff can give the prompts and requirements per role: then not every agent has to spend tokens on ‘Does this concern me?’”
>
> — blaumohn, 23.09.2026, translated from German

Same task, different role or different state: different handoff.
Each role also reads the task with `bd show`; the limit for the base
handoff is 5000 characters (`base_max_chars` in
[pyproject.toml](pyproject.toml)).

[Handoff to the implementer](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md)
in `rounding-1`, 906 characters:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md, Zeilen 8-10 -->
```text
Rolle: Umsetzer. Setze den Vorgang um und mach die Tests
des Repos grün. Widersprechen sich Tests oder Kriterien, rate nicht:
melde {"event": "blocked", "feedback": "…"} mit dem Widerspruch.
```
<!-- /zitat -->

[Handoff to the reviewer](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md)
in `rounding-1`, 1539 characters:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md, Zeilen 8-11 -->
```text
Rolle: Prüfer in getrennter Sitzung; du liest nur und startest keine Tests.
Prüfe jedes nummerierte Kriterium am Diff und am Prüfbericht.
Verletzt → fix mit Gegenbeispiel Eingabe → Ergebnis; nur der Mensch
kann es entscheiden → decision; sonst PASS.
```
<!-- /zitat -->

[Handoff to the implementer after the decision](docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md)
in `rounding-2`, 1173 characters:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md, Zeilen 3-3 -->
```text
Setze den Vorgang fort. Die Entscheidung des Menschen steht im Bead.
```
<!-- /zitat -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### Limit calls

> “80 % of the tokens for five hours in half an hour: that is a token thrower. No proportion between result and consumption.”
>
> — blaumohn, 16.09.2026, translated from German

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

> “With a project management graph, roles and flows, a state machine can give a model its context.”
>
> — blaumohn, 20.11.2026, translated from German

Since 12.11.2026 ki-dev has been restructuring itself with its own
runs. Above ki-dev works a **manager**: today an agent session (Claude
Opus) that follows fixed rules set by the human.

<pre>
 Human       goals and rules; accepts the work and pushes
    │
 Manager     picks the next task in the graph, cuts it small,
    │        picks models by remaining quota, starts the run,
    │        answers halts, writes one log line per run
    │        ◇ planned as code: bead graph traversal, flow chain
    │
 ki-dev      one run per task: flow, gates, limits, handoffs
    │
 Agents      Claude Code, Codex: a separate session per role
</pre>

- **The same commands:** the manager drives ki-dev like a human does
  (`start`, `resume`, `status`, `history`); ki-dev does not know this
  role.
- **Limits:** it writes tasks, profiles and check commands; the runs
  write the code. No `git push`, no change to `main`.
- **Without a manager:** you start the examples in this README yourself.

Rules, files and open points: [manager](docs/verwalter.en.md).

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
| 2026-11-22 | 6 |
| 2026-11-23 | 8 |
| 2026-11-24 | 16 |
| 2026-11-25 | 18 |

```bash
git log HEAD --since=2026-11-12T00:00:00Z --format=%cs --extended-regexp '--grep=^Generated-by: ki-dev( |$)'
```
<!-- /readme-selbst -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Try it

Steps 1 and 2 need no account and no tokens:

- **ki-dev:** Python ≥ 3.12 with `venv` and `pip`, Git ≥ 2.32.
- **Tasks:** Beads (`bd`). `make setup` builds the
  [pinned version](src/ki_dev/tool-versions.json) with Bash, Make, Go and a
  C compiler; Go and C are needed only for this build.[^bd]

Only step 3 calls models:

- **Agents:** accounts for [Codex CLI](https://github.com/openai/codex)
  and [Claude Code](https://code.claude.com/docs). The CLIs themselves
  come with the container image in the
  [verified versions](src/ki_dev/tool-versions.json).[^versions]
- **Container:** The example profile sets `[container]`: agents and
  tests run in the agent container (Docker). Beforehand run
  `make setup-runtime` (installs the launcher) and
  `./scripts/agent-container build`, and sign the CLIs in inside the
  container ([container guide](docker/agent/README.en.md)). Without Docker,
  step 2 remains.
- **Cost:** The run calls real models and uses tokens; the profile assigns
  the cheapest Codex model to the implementer and Claude Sonnet to the
  reviewer, both with effort `low`.

### 1. Set up

<!-- readme-script: readme-scripts/en/1-setup.sh -->
The first run needs network access and takes a few minutes to
build Beads.

```bash
git clone https://github.com/blaumohn/ki-dev.git ki-dev
cd ki-dev
make setup                          # venv with ki-dev and bd
export PATH="$PWD/.venv/bin:$PATH"  # ki-dev and bd for the steps below
```

<p align="right"><sub>✓ Run in an empty container · <a href="tests/readme/test_1_setup.sh">test</a></sub></p>
<!-- /readme-script -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### 2. Example without agents

```bash
make beispiel
```

Two runs of `rounding` in a few seconds. Only the answers of the
implementer and the reviewer are scripted
([script](examples/vorfuehren.sh)); tests, recheck and integration into
`main` are executed by ki-dev as in a run with agents
([test](tests/test_beispiel_vorfuehren.py)). The first run hands in a
version that knows only the four cases of the test (output is German:
`Umsetzer` = implementer, `Nachrechnen` = recheck, `erwartet` = expected):

<!-- beispiel-ausgabe -->
```text
Lauf abkuerzung: paused_interactive nach 1 Runde
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_rounding bestanden
  Runde 1  Review    PASS: Kriterien 1 bis 3 am Diff geprüft
  Runde 1  ki-dev    wrong
  Halt               escalation.recheck_wrong
  Nachrechnen:      0 → 100, erwartet 0; 49 → 100, erwartet 0; 350 → 300, erwartet 400 …
  main:             unverändert (rounding: Ausgangsstand)
```
<!-- /beispiel-ausgabe -->

The second run hands in the solution and ends with
`Fast-forward integriert` (fast-forward integrated).

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### 3. Example with agents

<!-- readme-script: readme-scripts/en/3-agenten.sh -->
In the same terminal, in the ki-dev clone:

```bash
eval "$(examples/anlegen.sh rounding clean)"
ki-dev -f implement_recheck start "$BEAD"
```

<p align="right"><sub>✓ Run with real agents · <a href="tests/readme/test_3_agenten.sh">test</a></sub></p>

```text
{
  "status": "finished"
}
```
<!-- /readme-script -->

`anlegen.sh` creates a disposable repo with a working worktree, profile and
task and changes into that worktree; `$BEAD` holds the task ID.
The run writes `rounding.py`, checks tests and review and computes further
cases before `main`. On success it reports `finished`; the result is in
the `main` branch of the neighbouring repo `../app`.

The run needs the container. Without `[container]`, ki-dev calls the
CLIs of the host with their settings: the reviewer has only read tools
there and cannot reach the task (`bd show`); the run then stops before
`main` instead of reporting `finished`.
<!-- bead: zx8w -->

The detailed guide [Stop on contradiction](docs/beispiele/halt-bei-widerspruch.en.md)
shows a contradiction with a decision and `resume`.

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Status

**Checked:**

| What | Checked | Limit | Evidence |
|---|---|---|---|
| **Framework without flow knowledge** | Role, phase and flow names such as `worker` or `implement` do not appear in the code of `runner/`, `ops/` and `handoff/`; they come from the flow files. | The shared pattern `reihe` names its roles `worker` and `review` itself. | [test](tests/test_schichten.py) |
| **With real agents** | The status lines of [steps 4 to 7](docs/beispiele/halt-bei-widerspruch.en.md) come from the last run (`make readme-live`). For both tasks the test also checks `main` with cases that neither the test nor the task names. | – | [test](tests/readme/test_9_ergebnis.sh) |
| **With scripted answers** | The demo completes correction, review and integration into `main`. The [minimal example](docs/beispiele/halt-bei-widerspruch.en.md) runs through to integration for every halt (question from `worker`, `decision` from `review`, test gate), the solvable task without a halt. | – | [demo test](tests/readme/test_8_demo.sh), [test](tests/test_readme_example_flow.py) |
| **Test gate** | Failing tests from the profile block integration: the check report goes back to the implementer, and the review is not asked after a red check run. Once the write attempts (`worker_attempts`, default 12) are used up, the run halts for a human. Entries with `stage = "final"` run only in the final check run after `PASS` and block there in the same way. | Without `[[tests]]` in the profile there is nothing to block. | [test](tests/test_review_gate_cli.py) |
| **Planning flows** | `map`, `graph` and `materialize` run through `start` and `resume` like `implement`; with scripted answers they reach `finished`. | No recording of a run with agents in the repository. | [test](tests/test_flow_map_start.py) |
| **Review questions** | The review answers every review question in [`implement.toml`](src/ki_dev/flow/implement.toml). If an answer is missing or empty, ki-dev rejects the response and has the review repeated; after three protocol attempts (`protocol_attempts`) the run halts. | An answer of "not checked" does not halt the run yet: a `PASS` with green tests still goes to `main`. | [test](tests/test_review_findings.py) |

**Missing until V1:**

- **Guidelines per role:** each step gets only the guidelines assigned
  to it ([test](tests/test_guideline_roles.py)). Which ones each role
  should get has not been tailored yet.

- **Packages in their own repositories:** `implement`, `investigate`
  and the planning flows still live under `src/ki_dev/flow/`, the other
  packages under `workflows/`. The goal is one repository per package.
  <!-- bead: sd2d.20 cak.7 -->
- **Manager as code:** today a human or an agent session picks the
  next task; bead graph traversal and the flow chain are planned
  ([ki-dev on itself](#ki-dev-on-itself)).
- **Usage protection while running:** ki-dev checks the usage limits
  before every agent call; it does not yet abort a running call that
  exceeds a limit
  ([usage protection](docs/ausfuehrer.de.md#verbrauchsschutz), German).
  <!-- bead: wu0.10 wu0.3 -->

Flattening is planned for planning sessions:

> “A planning session has no complete transcript after compaction: 80 % of the planning is rubbish.”
>
> — blaumohn, 08.09.2026, translated from German

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Extend it

Custom flows combine TOML for steps, transitions and roles with Python
for domain operations ([architecture](docs/vertiefung.en.md#architecture)).
Example packages and the boundary between framework and package:
[`workflows/`](workflows/README.en.md).

| You want … | Place |
|---|---|
| a custom flow | package in the search path `KI_DEV_FLOW_PATH` ([create a package](docs/ablaufpakete.en.md#first-run-of-your-own)); run on their own with `ki-dev -f FLOW start` |
| to connect another agent CLI | framework: an executor ([executors](docs/ausfuehrer.de.md#executoren), German) |
| to change roles, models or limits | profile ([step 3](docs/beispiele/halt-bei-widerspruch.en.md#3-save-the-profile)) |

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Contribute

One starting point: an answer of "not checked" to a review question
should halt the run for a human. Today a `PASS` with green tests still
goes to `main` ([status](#status)).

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

**Tests:** what each area checks is listed in the
[overview](tests/README.md) (German).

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

## Glossary

Identifiers in code and flow files are English. Comments, command
output, commit messages and most deeper docs are German. Words you
will meet in the output:

| German | Meaning |
|---|---|
| Ablauf | flow: the state machine in TOML |
| Ablaufpaket | flow package: a flow with its templates and optional Python operations |
| Gerüst | framework: runs any flow and knows no roles or steps |
| Vorgang | task: an issue in Beads with numbered criteria |
| Verwalter | manager: whoever picks the next task and answers halts, a human or an agent session |
| Profil | profile: who works, with which model and effort; tests and limits |
| Umsetzer, Prüfer | implementer (`worker`), reviewer (`review`) |
| Übergabe | handoff: the message a role gets for its step |
| Lauf, Runde | run; round (write, tests, review) |
| Halt | halt: the run waits for a human decision |
| Nachrechnen | recheck: a command of the profile with cases the implementer does not see |
| Abschluss, Übernahme | integration into `main` |
| bestanden, erwartet, unverändert | passed, expected, unchanged |
| Aufrufgrenze erreicht | call limit reached |

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## License

[MIT](LICENSE)

[^versions]: ki-dev reads a call's usage from the CLI's output format,
    which differs between versions. It therefore starts calls with usage
    limits only with the verified versions
    ([usage protection](https://github.com/blaumohn/ki-dev/blob/main/docs/ausfuehrer.de.md#verbrauchsschutz), German).

[^bd]: It builds bd 1.3.0 with bead field length limits that apply to every
    repo with ki-dev tasks. Each issue is a handoff of limited size, and bd
    reports fields that exceed the limits
    ([open PR](https://github.com/gastownhall/beads/pull/6902)).
