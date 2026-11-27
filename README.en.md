[Deutsch](README.md)

# ki-dev

ki-dev builds and runs workflows for AI agents: a workflow factory,
not a fixed dev-review loop. For individuals and small teams with few
subscriptions.

Example `implement`: agents report events, the package decides the
next step.

```text
Task → Worker ─done→ Tests → Reviewer ─PASS→ Result
          │                        └─fix→ another round
          └─blocked→ Pause → Human decides → resume
```

## Problems and answers

- **Missing the task:** “To the waiter: I ordered a fish, and you bring me a kilo of peanuts!” (19.11.)

  Model-free tests run first. Failing tests block review and
  integration (transferring the checked result to the configured
  target, e.g. `main`); a partial run reaches only an
  interim review, never approval. Then a second agent judges in its own
  session: read-only, with task, diff, and check report, not
  the worker's history. ki-dev enforces read-only access in the agent
  container; otherwise the package prescribes it.
  [Tests before review](src/ki_dev/flow/implement.toml)
  [Failing tests block integration](tests/test_review_gate_cli.py#L208)
  [Partial run not approved](tests/test_manual_review_handoffs.py#L198)
  [Reviewer mounted read-only](tests/test_role_worktree_read.py#L38)
  [Reviewer gets task, diff, report](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md)

- **The unsolvable:** “Not solvable means: it cannot solve it and should report that. If it tries to change the file, that is a failure.” (17.11.)

  The worker reports `blocked` instead of guessing. The run pauses for
  a decision and continues there once answered; only a pause needs
  outside input. Acceptance and pushing stay human: integration
  writes only the local target ref, ki-dev never pushes.
  [Pause and resume](docs/beispiele/README.en.md#rounding)
  [Decision reaches worker](docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md)
  [Answer resumes run](tests/test_runner_cli_resume.py#L259)
  [Integration only to local target ref](tests/test_review_gate_cli.py#L199)

- **Growing contexts:** “Global prompts like AGENTS.md mean large overhead and incoherence.” (25.10.)

  From task, role, step, and run, each call gets only the excerpt it
  needs. Important parts drown in growing text, and every call pays
  for every word sent.
  [Worker gets its excerpt](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md)
  [Workflow sets handoff order](tests/test_handoff_context.py#L70)

- **Consumption:** “Token consumption is the agent's heartbeat.” (19.09.)

  The profile caps steps, agent calls, fresh tokens, cost, and remaining
  quota per run, context size per session. A reached limit or missing
  required measurement pauses the run; `resume` continues it there.
  [Call limit stops run](tests/test_runner_dispatch_budget.py#L274)
  [Missing measurement stops run](tests/test_runner_dispatch_budget.py#L259)
  [Limit stops run](tests/test_runner_limits.py#L323)
  [Resuming at the pause](tests/test_runner_limits.py#L369)

## Workflow factory

A workflow is a package (TOML and operations) setting roles, states,
and transitions. Your own package, even external, is picked
at startup (`-f NAME`) without changing ki-dev. The profile assigns
roles, checks, and limits. Kinds of work: `implement` changes,
`investigate` examines, `materialize` makes a task executable. Beyond
programming, `blindtest` has a reader without tools answer questions
solely from a given text.
[External package runs](tests/test_flow_package_external.py#L101)
[Reader answers without tools](workflows/blindtest/blindtest.toml)
[Reader gets only text and question](tests/test_workflow_blindtest.py#L139)

Commands operate ki-dev, so an AI manager can also create tasks, start
runs, and answer pauses.
[Any caller can resume](tests/test_runner_cli_resume.py#L259)

## Own operation

An AI manager runs ki-dev itself
([as of a60a7afb](https://github.com/blaumohn/ki-dev/blob/a60a7afbf9b6e2ec046e2bb30b623c9087d3d988/README.md#ki-dev-an-sich-selbst)).
Since 02.11., ki-dev made 314 runs on itself: 224 `implement`,
25 `materialize`, 20 `investigate` (as of 26.11.);
223 commits carry `Generated-by: ki-dev` (as of 342177c).
A case: a strong model (Claude Fable 5.2, co-author of
[6fb726d](https://github.com/blaumohn/ki-dev/commit/6fb726d90a6ca67d81d97239d6ef8474da42760c)
and [d05fe10](https://github.com/blaumohn/ki-dev/commit/d05fe108dd2a237f5b35d694d821ec13703b8dd2))
alone in one session deleted the old executor and wording tests.
`investigate` found four behavior checks lost there, `implement`
restored them
([d048a916](https://github.com/blaumohn/ki-dev/commit/d048a916e0f2dd7fac89a4d5eb59062e6924e82d)).
The lesson: a single session without independent review was not
enough.

## Outlook

Planned: the manager picks workflows and profiles itself, planning
sessions get condensed, consumption becomes an operating signal.

## Try it

### 1. Set up

<!-- readme-script: readme-scripts/en/1-setup.sh -->
Start in an empty directory. For `make setup` you need network access,
Git ≥ 2.32, Python ≥ 3.12 with `venv` and `pip`, Bash, and Make, plus
Go and a C compiler to build Beads. Beads is the task tracker ki-dev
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
`main`.
To run with real agents, you need access to a model and an installed,
signed-in agent CLI, the command-line program of an agent such as
Codex or Claude Code; `make setup-agents` installs Codex and Claude
Code.
<!-- /readme-script -->

The [examples page](docs/beispiele/README.en.md) has an account-free
demonstration, a walkthrough with real agents, and six recorded runs.

## Project

Workflows live in [src/ki_dev/flow/](src/ki_dev/flow/) and
[workflows/](workflows/). `workdir init` creates a repository with an
open task and input file copies
([Task and input copies](tests/test_workdir_init.py#L98)).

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

[Project working rules (German)](docs/arbeitsregeln.de.md) · [MIT license](LICENSE)
