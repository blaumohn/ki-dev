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

## Why

- **Missing the task:** “To the waiter: I ordered a fish, and you bring me a kilo of peanuts!” (19.11.)
- **The unsolvable:** “Not solvable means: it cannot solve it and should report that. If it tries to change the file, that is a failure.” (17.11.)
- **Growing contexts:** “Global prompts like AGENTS.md mean large overhead and incoherence.” (25.10.)
- **Consumption:** “Token consumption is the agent's heartbeat.” (19.09.)

## What ki-dev does

**Workflow factory.** A workflow is a package (TOML and operations)
setting roles and next steps. Chosen at startup (`-f NAME`), it can live
outside ki-dev; ki-dev itself stays unchanged. The profile assigns roles
and sets checks. Kinds of work: `implement` changes, `investigate`
examines, `materialize` makes a task executable.
[External package runs](tests/test_flow_package_external.py#L101)
[Three ordered answers](tests/test_flow_package_own_ops.py#L228)
[Investigation with review](tests/test_investigate_flow.py#L72)
[materialize.toml](src/ki_dev/flow/materialize.toml)

**Handoff per call.** Each call gets only its excerpt of task, role,
step, and run.
[Worker handoff](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md)
[Workflow sets handoff order](tests/test_handoff_context.py#L70)

**Consumption.** The profile caps steps, agent calls, fresh tokens,
cost, and remaining quota per run, context size per session. A reached
limit or missing required measurement pauses the run; `resume`
continues there.
[Call limit stops run](tests/test_runner_dispatch_budget.py#L274)
[Resuming](tests/test_runner_limits.py#L369)

**Pause and independent review.** The worker reports an obstacle
(`blocked`) instead of guessing.
The run pauses until answered, then continues. Only a pause needs an
outside answer, from the human or an AI manager for them; acceptance
and pushing stay human.
[Pause and resume](docs/beispiele/README.en.md#rounding)
[Decision in handoff](docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md)
[Answer resumes run](tests/test_runner_cli_resume.py#L259)

Failing tests block review and integration. Then the reviewer judges
in a separate session: it changes nothing and sees only task,
diff, and check report, not the worker's history.
[Reviewer handoff](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md)
[Failing tests block integration](tests/test_review_gate_cli.py#L208)

**Own operation.** The manager, an AI agent, creates tasks, starts and
resumes runs (`start`, `resume`), and answers pauses
([as of a60a7afb](https://github.com/blaumohn/ki-dev/blob/a60a7afbf9b6e2ec046e2bb30b623c9087d3d988/README.md#ki-dev-an-sich-selbst)).
Since 02.11., ki-dev made 314 runs on itself, of which 224
`implement`, 25 `materialize`, and 20 `investigate` (as of 26.11.);
223 commits carry `Generated-by: ki-dev` (as of 342177c).
A case: a strong model (Claude Fable 5.2, co-author of
[6fb726d](https://github.com/blaumohn/ki-dev/commit/6fb726d90a6ca67d81d97239d6ef8474da42760c)
and [d05fe10](https://github.com/blaumohn/ki-dev/commit/d05fe108dd2a237f5b35d694d821ec13703b8dd2))
alone in one session deleted the old executor and wording tests. An
investigation (`investigate`) found four behavior checks lost there; an
implementation run restored them
([d048a916](https://github.com/blaumohn/ki-dev/commit/d048a916e0f2dd7fac89a4d5eb59062e6924e82d)).
Hence: workflows with independent review, not single sessions.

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

[Project working rules (German)](docs/arbeitsregeln.de.md) · [MIT license](LICENSE)
