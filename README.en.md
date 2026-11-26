[Deutsch](README.md)

# ki-dev

ki-dev runs repeatable workflows for AI agents in Git repositories.

```text
Task → [Work → Tests and review] ─┬→ Result
                                  ├→ Rework → another round
                                  └→ Pause → Human decides
```

The **framework** runs workflows and provides shared operations and
adapters through which people and agents receive tasks and reply.
A **workflow package** defines roles, steps, and transitions in TOML and
can provide its own Python operations. The **profile** selected at
startup assigns the roles and sets tests and call limits. Packages and
profiles are separate from the framework.

## ki-dev develops ki-dev

In `gegenpruefung-1`, `investigate` found four lost behavior checks
after two commits co-authored by Fable 5.2. `implement` restored them
in `nachzug-1`.
[6fb726d](https://github.com/blaumohn/ki-dev/commit/6fb726d90a6ca67d81d97239d6ef8474da42760c) ·
[d05fe10](https://github.com/blaumohn/ki-dev/commit/d05fe108dd2a237f5b35d694d821ec13703b8dd2) ·
[d048a916](https://github.com/blaumohn/ki-dev/commit/d048a916e0f2dd7fac89a4d5eb59062e6924e82d)

## Where the workflows live

Browse the [bundled packages](src/ki_dev/flow/) and
[additional workflows](workflows/).

The November 25, 2026 survey covered 265 runs on ki-dev and 20 external
runs. It found demonstration runs for
`implement_recheck` and `schichten`, and mock runs or test fixtures for
`map`, `graph`, `materialize`, `reihe`, `kurz`, and `umgebung`.

## What you can verify

- ki-dev starts external packages. [Test K-01](tests/test_flow_package_external.py#L101)
- Packages can run their own operations. [Test K-02](tests/test_flow_package_own_ops.py#L228)
- The workflow sets the order of handoff sections. [Test K-03](tests/test_handoff_context.py#L70)
- Failing tests block integration. [Test K-04](tests/test_review_gate_cli.py#L208)
- An answer resumes a paused run. [Test K-05](tests/test_runner_cli_resume.py#L259)
- ki-dev limits calls for executors that count them. [Test K-06](tests/test_runner_dispatch_budget.py#L274)
- `workdir init` creates a repository, a task, and input copies. [Test K-07](tests/test_workdir_init.py#L98)
- `investigate` sends its finding for review. [Test K-08](tests/test_investigate_flow.py#L72)

## Rounding cents in a recorded run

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
Go and a C compiler to build Beads.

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
scripted answers. The review requests a correction and accepts the
second round. ki-dev runs the tests and integrates the result into
`main`.

```bash
make demo
```

<p align="right"><sub>✓ Run in an empty container · <a href="tests/readme/test_8_demo.sh">test</a></sub></p>

```text
Demo-Verlauf (Platzhalter-Agenten mit vorgegebenen Antworten):
Lauf demo: finished nach 2 Runden
  Runde 1  Umsetzer  done
  Runde 1  Tests     mock-datei bestanden
  Runde 1  Review    fix (AC1): vorgegebene Antwort
                     fake_only: nichts gefunden
                     invalid_input: nichts gefunden
                     open_notes: nichts gefunden
                     out_of_scope: nichts gefunden
  Runde 2  Umsetzer  done
  Runde 2  Tests     mock-datei bestanden
  Runde 2  Review    PASS…
  Runde 2  ki-dev    frozen
  Runde 2  ki-dev    history_finalized
  Runde 2  ki-dev    final_ok
  Runde 2  ki-dev    integrated
  Abschluss          Fast-forward integriert
Datei auf main: ziel/MOCK.md
  Runde demo:1
  Runde demo:3
```

The result file `ziel/MOCK.md` is on `main` in the demo directory.
That directory is two levels above the printed run directory,
`runs/demo`.
<!-- /readme-script -->

To run with real agents, you need access to a model.

## Project

[Project working rules (German)](docs/arbeitsregeln.de.md) · [MIT license](LICENSE)
