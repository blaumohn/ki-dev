[Deutsch](README.md)

# ki-dev

ki-dev runs repeatable workflows for AI agents in Git repositories.

```text
Task → [Work → Tests and review] ─┬→ Result
                                  ├→ Rework → another round
                                  └→ Pause → Human decides
```

The **framework** runs workflows and provides shared building blocks
such as handoffs to agents and run logs. A **workflow package** defines roles such
as worker and reviewer, steps, and transitions in TOML and can provide
its own Python operations. The **profile** selected at startup assigns
roles, sets tests, and caps agent calls where ki-dev can count
them. Packages and profiles live outside the framework. Bundled packages
use the same framework: `implement` makes a change and checks it,
`investigate` examines a question and has the finding reviewed,
`materialize` makes a rough task ready to carry out.

## ki-dev develops ki-dev

An investigation (`investigate`) found four behavior checks missing after
two changes co-authored by the AI model Fable 5.2. An implementation
(`implement`) restored them.
[6fb726d: earlier workflow engine removed](https://github.com/blaumohn/ki-dev/commit/6fb726d90a6ca67d81d97239d6ef8474da42760c) ·
[d05fe10: doc wording tests removed, among others](https://github.com/blaumohn/ki-dev/commit/d05fe108dd2a237f5b35d694d821ec13703b8dd2) ·
[d048a916: checks restored](https://github.com/blaumohn/ki-dev/commit/d048a916e0f2dd7fac89a4d5eb59062e6924e82d)

## Where the workflows live

[Bundled packages](src/ki_dev/flow/) · [additional workflows](workflows/)

The November 25, 2026 survey covered 265 runs on ki-dev and 20 on other
repositories. Among them, demonstration runs covered `implement_recheck`
(implementation with a second check) and `schichten` (implementation
with a check per rule). Six more workflows are backed only by
scripted answers or test fixtures.

## What you can verify

- ki-dev starts external packages. [Test K-01](tests/test_flow_package_external.py#L101)
- Packages can run their own operations. [Test K-02](tests/test_flow_package_own_ops.py#L228)
- The workflow orders the sections of a handoff. [Test K-03](tests/test_handoff_context.py#L70)
- Failing tests block integration. [Test K-04](tests/test_review_gate_cli.py#L208)
- An answer resumes a paused run. [Test K-05](tests/test_runner_cli_resume.py#L259)
- ki-dev caps agent calls where it can count them. [Test K-06](tests/test_runner_dispatch_budget.py#L274)
- `workdir init` creates a repository with an open task and input file copies. [Test K-07](tests/test_workdir_init.py#L98)
- `investigate` sends its finding for review. [Test K-08](tests/test_investigate_flow.py#L72)

## Rounding cents

Conflicting tests for halfway values pause the run. A person chooses to
round halfway values up and corrects the task. The run resumes, checks
the solution, and integrates it.
[Run history](docs/beispiele/rounding/laeufe/rounding-2/history.txt) ·
[Worker handoff](docs/beispiele/rounding/laeufe/rounding-1/handoff-worker.md) ·
[Reviewer handoff](docs/beispiele/rounding/laeufe/rounding-1/handoff-review.md) ·
[Handoff after the decision](docs/beispiele/rounding/laeufe/rounding-2/handoff-worker-after-decision.md)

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

## Project

[Project working rules (German)](docs/arbeitsregeln.de.md) · [MIT license](LICENSE)
