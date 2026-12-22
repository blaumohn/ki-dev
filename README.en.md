[Deutsch](README.md)

# ki-dev

**ki-dev is a workflow factory for AI agents:** Claude Code, Codex, or
a local model. A workflow is a package of TOML and Python. It defines
which role works when, what is checked first, and where the run
pauses. Built for individuals and small teams with few subscriptions.

<pre>
          <a href="#workflow-factory">Workflow package</a>   TOML + Python: roles, states, transitions
                  │          implement · investigate · blindtest · your own
                  ▼
            ┌─────────────────────────────────────┐
 <a href="docs/beispiele/README.en.md#2-create-the-task">Task</a> ──▶   │ ki-dev runs the workflow            │ ──▶ <a href="docs/beispiele/README.en.md#6-inspect-the-result">Result</a>
 issue with │  · <a href="#the-agent-misses-the-task">Gates</a>: tests, then a reviewer    │     integrated into main
 criteria   │  · <a href="#the-agent-keeps-trying-instead-of-reporting">Pause instead of guessing</a>        │
            │  · per call only the <a href="#contexts-grow-until-what-matters-drowns">handoff</a> needed │ ──▶ <a href="docs/beispiele/README.en.md#5-decide">Pause</a>
            │  · <a href="#consumption-out-of-proportion-to-the-result">Consumption</a> measured and capped  │     decision, then resume
            └─────────────────────────────────────┘
                  ▲
               <a href="docs/beispiele/README.en.md#3-save-the-profile">Profile</a>       model per role, check commands, limits
</pre>

ki-dev is the main tool of its own development:
[314 runs and 240 commits from runs](#in-operation) since 02.11.

## Contents

<!-- readme-inhalt -->

- [Four problems, four answers](#four-problems-four-answers)
  - [The agent misses the task](#the-agent-misses-the-task)
  - [The agent keeps trying instead of reporting](#the-agent-keeps-trying-instead-of-reporting)
  - [Contexts grow until what matters drowns](#contexts-grow-until-what-matters-drowns)
  - [Consumption out of proportion to the result](#consumption-out-of-proportion-to-the-result)
- [Workflow factory](#workflow-factory)
- [In operation](#in-operation)
- [Examples](#examples)
- [Try it](#try-it)
  1. [Set up](#1-set-up)
  2. [Run the demo](#2-run-the-demo)
- [Outlook](#outlook)
- [Project](#project)

<!-- /readme-inhalt -->

## Four problems, four answers

Nothing to run here: for each problem a sentence by the author from
his work with agents ([quote catalog](docs/zitate.toml)), ki-dev's
answer, and an excerpt from a recorded run with real agents (output in
German). The runs use the `implement` workflow or a variant:

```text
Task → Worker ─done→ Tests → Reviewer ─PASS→ Integration into main
          │                        └─fix→ another round
          └─blocked→ Pause → Decision → resume
```

### The agent misses the task

> “To the waiter: I ordered a fish, and you bring me a kilo of peanuts!” (19.11.)

Agents deliver something else, or more, than ordered. So two gates
stand before integration into `main`:

1. **Tests, without a model.** Red means: the check report goes back
   to the worker, no review, no integration.
2. **A second agent as reviewer** (`Review` in the excerpts), in its
   own session and read-only. It gets task, diff, and check report,
   not the worker's history.

Recording [schichten-2](docs/beispiele/README.en.md#schichten): the
tests pass. The reviewer still finds a violation of the second
acceptance criterion (`AC2`) and demands a correction (`fix`).

<!-- zitat: docs/beispiele/schichten/laeufe/schichten-2/history.txt, Zeilen 1-4 -->
```text
Lauf schichten-2: finished nach 2 Runden
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_slug bestanden
  Runde 1  Review    fix (AC2): AC2 verletzt: zerlegte Umlaute ("Müller") →…
```
<!-- /zitat -->

Round 2 brings the correction, the reviewer reports `PASS`, ki-dev
integrates into `main`
([full history](docs/beispiele/schichten/laeufe/schichten-2/history.txt)).

**Evidence:**
[Red tests block integration](tests/test_review_gate_cli.py#L208) ·
[Reviewer mounted read-only](tests/test_role_worktree_read.py#L38) ·
[What the reviewer gets](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md)

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### The agent keeps trying instead of reporting

> “Not solvable means: it cannot solve it and should report that. If it tries to change the file, that is a failure.” (17.11.)

Facing an unsolvable task, agents look for detours instead of
stopping. In ki-dev the obstacle is a valid answer: the worker reports
`blocked`, the run pauses, and after the decision `resume` continues
at the same place.

Recording [rounding-2](docs/beispiele/README.en.md#rounding): two
tests demand incompatible rounding rules. The human fixes the rule in
the task and answers `correct`.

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

- **Only at a pause** does a run need someone from outside: a human or
  an AI agent acting as manager.
- **Acceptance and pushing** stay with the human. Integration writes
  only the [local target ref](tests/test_review_gate_cli.py#L199);
  ki-dev never pushes.

**Evidence:**
[The pause reason verbatim](docs/beispiele/rounding/laeufe/rounding-2/haltgrund.txt) ·
[Handoff after the decision](docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md) ·
[The answer resumes the run](tests/test_runner_cli_resume.py#L259)

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### Contexts grow until what matters drowns

> “Global prompts like AGENTS.md mean large overhead and incoherence.” (25.10.)

Rules and history grow into one big text in which what matters
drowns, and every call pays for every word sent along. So ki-dev
assembles a handoff per call: from task, role, workflow step, and the
run so far. In this parameterized handoff, the project decides what goes
in: the workflow defines the building blocks and their order per role;
the task and its parent tasks supply content for them.

Recording [rounding-1](docs/beispiele/README.en.md#rounding): the
whole
[handoff to the worker](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md)
has 906 characters. Its core:

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md, Zeilen 8-10 -->
```text
Rolle: Umsetzer. Setze den Vorgang um und mach die Tests
des Repos grün. Widersprechen sich Tests oder Kriterien, rate nicht:
melde {"event": "blocked", "feedback": "…"} mit dem Widerspruch.
```
<!-- /zitat -->

- **Another role, another text:** the reviewer of the same run gets
  [its own handoff](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md).
- **Capped:** the base of a handoff has at most 5000 characters
  ([`base_max_chars`](pyproject.toml#L63-L65)).
- **Context from the parent task:** every parent task up to the root
  passes a short section with goal and idea into the handoff of its
  children (`metadata.handoff.parent_context`, in the workflow the
  `parent_sections` building block). This guards against
  misinterpretation, by the worker too. That turns a task's scope into a
  filter: tasks with the same scope, such as module, docs, or security,
  sit under one parent task whose section and guideline choice apply to
  all children. If a parent task lacks the section,
  [the run does not start](tests/test_start_inputs.py#L344).
- **Rules as data:** from the repository's
  [guidelines](.ki-dev/leitlinien/), each step gets only its sections.
  That is why [`AGENTS.md`](AGENTS.md) and [`CLAUDE.md`](CLAUDE.md)
  are empty.

**Guidelines per task:** one technique of the parameterized handoff is
`metadata.handoff.guidelines`: per source (YAML path), `add` lists extra
and `remove` dropped section IDs, starting from the selection by role.
This also applies on parent tasks, and the nearer level wins. In
workflows with guidelines (at least one turn with the `guidelines`
building block), unknown sources or section IDs abort start and resume
with exit 2; the message names bead ID and field path. A task's metadata
then looks like this, for example:

```json
{"handoff": {"guidelines": {
  ".ki-dev/leitlinien/programmierleitlinie.de.yaml":
    {"add": ["ressourcen"], "remove": ["tests-sicherheit"]}}}}
```

ki-dev can also ship a source, in the same `ki_dev:NAME` form as
`pattern_catalog`: `{ shipped = "ki_dev:ablaufentwurf" }` gives repos
that build workflows or workflow packages the requirements for workflow
design; turns of their own package workflows get nothing from it.

**Evidence:**
[The workflow defines the handoff's structure](tests/test_handoff_context.py#L70) ·
[Guideline selection per step](tests/test_guideline_roles.py#L47) ·
[Choice in the bead and in parent beads](tests/test_guideline_levels.py#L99) ·
[Parent sections across three levels](tests/test_parent_sections.py#L41)

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### Consumption out of proportion to the result

> “Token consumption is the agent's heartbeat.” (19.09.)

Without a limit an agent keeps working even when consumption is out
of proportion to the result. So ki-dev measures before every call. If
a limit from the profile is reached or a required measurement is
missing, the run pauses; `resume` continues there.

- **Per run:** steps, agent calls, fresh tokens, cost, remaining
  account quota.
- **Per session:** context size.

Without `max_agent_calls` the default is 6 per phase of the flow;
a value in the profile applies to the whole run.

When the remaining quota runs low, the run can wait instead of
pausing. `quota_wait_max_s` limits the total waiting time of a run in
seconds; the default 0 disables waiting. If only the quota reserve is
undercut, the reset time is known and the wait fits within that limit,
the run waits (`quota_waiting`) until the reset plus 60 s, measures
again and then calls. Without a fresh measurement afterwards,
`unmeasured_quota` decides: `run` calls and records a note, `halt`
pauses. A limit error from the call itself still pauses the run.
The planned waiting time counts in full towards this total as soon as
the wait begins, even if the run aborts while waiting and is continued
with `resume`.

Recording [rounding-3](docs/beispiele/README.en.md#rounding) with a
limit of one call: the run stops before the reviewer.

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-3/profile.toml, Zeilen 27-28 -->
```toml
[limits]
max_agent_calls = 1             # Verbrauchsgrenze des ganzen Laufs: ein Aufruf
```
<!-- /zitat -->

<!-- zitat: docs/beispiele/rounding/laeufe/rounding-3/history.txt, Zeilen 1-4 -->
```text
Lauf rounding-3: stopped nach 1 Runde
  Runde 1  Umsetzer  done
  Runde 1  Tests     test_rounding bestanden
  Halt               Aufrufgrenze erreicht: 1
```
<!-- /zitat -->

**Evidence:**
[A limit stops the run](tests/test_runner_limits.py#L305) ·
[A missing measurement stops the run](tests/test_runner_dispatch_budget.py#L259) ·
[Resuming at the pause](tests/test_runner_limits.py#L351)

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Workflow factory

A workflow is a package: a TOML file with roles, states, and
transitions, plus Python operations of its own where needed. It is
picked at start like with `make -f`: `ki-dev -f NAME start TASK`. A
transition from the smallest package, [`kurz`](workflows/kurz/) with
47 lines of TOML and 16 lines of Python:

<!-- zitat: workflows/kurz/kurz.toml, Zeilen 39-42 -->
```toml
[[transition]]
source = "count"
event = "counted"
target = "read"
```
<!-- /zitat -->

The package defines which roles exist: besides programming, for
example investigating or checking texts.

| Workflow | Work | In use |
|---|---|---|
| [`implement`](src/ki_dev/flow/implement.toml) | implement a change, test, review, integrate | 224 runs on ki-dev itself |
| [`investigate`](src/ki_dev/flow/investigate.toml) | examine a question and have the finding reviewed, read-only | found the lost checks in the [case below](#in-operation) |
| [`materialize`](src/ki_dev/flow/materialize.toml) | make a rough task ready to execute and cut it into children when needed | 25 runs on ki-dev itself |
| [`blindtest`](workflows/blindtest/) | a reader without tools answers questions from a text alone | comprehension test of this README: 14 questions to a local model |

- **Your own package:** a folder on the search path
  `KI_DEV_FLOW_PATH`, outside ki-dev; ki-dev itself stays unchanged.
- **More packages:** [`workflows/`](workflows/), among them `reihe`
  for one task over many inputs.

**Evidence:**
[External package runs without changing ki-dev](tests/test_flow_package_external.py#L101) ·
[The reader gets only text and question](tests/test_workflow_blindtest.py#L139)

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## In operation

ki-dev is the main tool of its own development. The runs are started
by an AI agent acting as manager: it creates tasks, starts runs, and
answers pauses, with the same commands a human uses.

<pre>
 Human      sets goals and rules, accepts, pushes
    │
 Manager    AI agent: creates tasks, starts runs, answers pauses
    │
 ki-dev     one run per task: workflow, gates, limits, handoffs
    │
 Agents     one session per role; they write the code
</pre>

- **314 runs** on ki-dev itself since 02.11., among them 224
  `implement`, 25 `materialize`, and 20 `investigate` (as of 26.11.).
- **240 commits** carry the trailer `Generated-by: ki-dev` with the ID
  of their run (as of 27.11.). To recount:
  `git log --oneline --grep='^Generated-by: ki-dev' | wc -l`.
- **Second repository:** since 26.11. another manager runs ki-dev on a
  PHP project,
  [shared-hosting-site-toolkit](https://github.com/blaumohn/shared-hosting-site-toolkit);
  the first 7 commits from runs were made there the same day.

**A case from operation:**

1. **Error:** a strong model (Claude Fable 5.2), alone in one session,
   deleted the old executor
   ([6fb726d](https://github.com/blaumohn/ki-dev/commit/6fb726d90a6ca67d81d97239d6ef8474da42760c)).
   Four behavior checks that should have stayed were lost with it.
2. **Finding:** an `investigate` run found the four gaps.
3. **Fix:** an `implement` run restored the checks
   ([d048a916](https://github.com/blaumohn/ki-dev/commit/d048a916e0f2dd7fac89a4d5eb59062e6924e82d)).

The lesson: a single session is not enough without independent
review, not even with a strong model. That is why the
[second agent](#the-agent-misses-the-task) belongs in the workflow.

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Examples

The [examples page](docs/beispiele/README.en.md) offers three ways in:

| Example | Shows | Effort |
|---|---|---|
| [Six recordings](docs/beispiele/README.en.md#recorded-runs) | runs with real agents: history, handoffs, profile, event log | read only |
| [Demonstration](docs/beispiele/README.en.md#demonstration-without-accounts) | a shortcut passes tests and reviewer; the recheck stops it before `main` | `make beispiel`, no accounts |
| [Walkthrough](docs/beispiele/README.en.md#walkthrough-with-real-agents) | a contradiction in the task: pause, decision, integration, in seven steps | an account for Claude Code, Docker |

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Try it

Two command blocks, no accounts and no tokens. Each status line comes
from `make readme-check`: the block ran like this in an empty
container; the output below it is from that run.

### 1. Set up

<!-- readme-script: readme-scripts/en/1-setup.sh -->
Start in an empty directory. For `make setup` you need network access,
Git ≥ 2.32, Python ≥ 3.12 with `venv` and `pip`, Bash, and Make, plus
Go and a C compiler to build Beads; `make test` also needs `ps`
(package `procps`). Beads is the task tracker ki-dev
reads its tasks from; `bd` is its command-line tool.

```bash
git clone https://github.com/blaumohn/ki-dev.git ki-dev
cd ki-dev
make setup
export PATH="$PWD/.venv/bin:$PATH"
```

<p align="right"><sub>✓ Run in an empty container · <a href="tests/readme/test_1_setup.sh">test</a></sub></p>

```text
Usage: ki-dev [OPTIONS] COMMAND [ARGS]...
bd version 1.3.0
```
<!-- /readme-script -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

### 2. Run the demo

<!-- readme-script: readme-scripts/en/8-demo.sh -->
Stay in the clone. The demo runs the `implement` workflow with
scripted answers instead of real agents. The review requests a
correction and accepts the second round. ki-dev runs the tests and
integrates the result into `main`.

```bash
make demo
```

<p align="right"><sub>✓ Run in an empty container · <a href="tests/readme/test_8_demo.sh">test</a></sub></p>

```text
Demo-Lauf mit vorgegebenen Antworten:
Runde 1  Umsetzung  abgegeben
Runde 1  Tests      bestanden
Runde 1  Prüfung    Korrektur verlangt
Runde 2  Umsetzung  Korrektur abgegeben
Runde 2  Tests      bestanden
Runde 2  Prüfung    angenommen
Übernahme  ziel/MOCK.md auf main
```

The output ends with `Laufverzeichnis: <demo directory>/runs/demo`.
Two levels up, the result file `<demo directory>/ziel/MOCK.md` is on
`main`. To continue with real agents, follow the
[walkthrough](docs/beispiele/README.en.md#walkthrough-with-real-agents).
<!-- /readme-script -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Outlook

Planned, not built yet:

- **Flattening:** long planning sessions are condensed into a state
  without history.
- **Consumption as a signal:** measurements help to cut tasks and
  estimate budgets.
- **A manager with more latitude:** it picks workflow and profile per
  task itself.

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Project

| Place | Content |
|---|---|
| [`src/ki_dev/`](src/ki_dev/) | framework: runner (`runner/`), handoffs (`handoff/`), agent adapters (`adapter/`) |
| [`src/ki_dev/flow/`](src/ki_dev/flow/) · [`workflows/`](workflows/) | workflow packages and their patterns |
| [`examples/`](examples/) · [`docs/beispiele/`](docs/beispiele/README.en.md) | example inputs · guide and recordings |
| [`tests/`](tests/README.md) | about 4000 test cases, overview by area (German) |

How framework, workflow package and profile work together in the code,
and where process, mount, run data and commit arise, is shown in the
[system design (German)](docs/systementwurf.de.md).

<!-- readme-script: readme-scripts/en/7-entwickeln.sh -->
Checks in the clone; `readme-check` needs Docker, `spec-test`
may end red:

```bash
make test
make spec-test
make readme-check
```

<p align="right"><sub>○ Not checked: make readme-check is this run · <a href="tests/readme/test_7_entwickeln.sh">test</a></sub></p>
<!-- /readme-script -->

[Project working rules (German)](docs/arbeitsregeln.de.md) ·
[MIT license](LICENSE) · Questions and collaboration: open an issue or
contact [@blaumohn](https://github.com/blaumohn).
