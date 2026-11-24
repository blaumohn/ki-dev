[← README](../README.en.md) · [Deutsch](vertiefung.de.md)

# Deep dive into the minimal example

This page goes deeper into the [minimal example](beispiele/halt-bei-widerspruch.en.md#overview):
how the flow is defined, what a run records and how ki-dev's parts work
together. The commands assume the [setup](../README.en.md#1-set-up).

## Contents

<!-- readme-inhalt -->

- [Demo without model access](#demo-without-model-access)
- [Flow rules](#flow-rules)
- [Event log](#event-log)
- [Architecture](#architecture)
- [Design decision](#design-decision)
- [Another example: planning](#another-example-planning)
- [Runtime installation for development runs](#runtime-installation-for-development-runs)

<!-- /readme-inhalt -->

## Demo without model access

<!-- readme-script: readme-scripts/en/8-demo.sh -->
In the ki-dev clone after the [setup](../README.en.md#1-set-up). The demo
runs a separate task with scripted answers, without model access: a
placeholder appends to `MOCK.md`, the review asks for a correction and
accepts round 2.

```bash
make demo
```

<p align="right"><sub>✓ Run in an empty container · <a href="../tests/readme/test_8_demo.sh">test</a></sub></p>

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

The history comes from `ki-dev -f implement history`, as in
[step 6](beispiele/halt-bei-widerspruch.en.md#6-check-the-result) of the minimal example. The
printed run directory contains the log and intermediate results. The
demo shows the control flow with scripted answers; what an agent
achieves is shown by the run in the minimal example.
<!-- /readme-script -->

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Flow rules

`implement` is included. Its roles are `worker` (implementer) and `review`
(reviewer). The flow defines permissions (`beads`, `worktree`) and the
usage purpose (`purpose`, default `implementation`) under `[roles.NAME]`.
The profile assigns executors and may only restrict permissions; the only
exception is `host`
([profile and start, German](ausfuehrer.de.md#profil-und-start)).
Names, phase kind and usage purpose do not grant permissions. An excerpt from
[`implement.toml`](../src/ki_dev/flow/implement.toml):

```toml
[phase.role]
write = "worker"
review = "review"
correction = "worker"
```

**The flow determines the response to an answer.** For example, `fix`
returns to implementation while another round is allowed.
`changes_rounds = 2` in the [profile](beispiele/halt-bei-widerspruch.en.md#3-save-the-profile) allows up to two
correction rounds after the initial implementation.
A [state-space test](../tests/test_flow_review.py) checks that every
loop in `implement` is bounded before requiring a human decision.

<details>
<summary>The correction loop in TOML</summary>

```toml
[[pattern.review_core.transition]]
source = "review"
event = "fix"
target = "review"
cond = ["!rounds_left"]
actions = ["note_verdict"]
escalation = "changes_rounds_exhausted"

[[pattern.review_core.transition]]
source = "review"
event = "fix"
target = "correction"
cond = ["rounds_left", "attempts_left"]
actions = ["note_verdict", "count_round", "count_attempt"]
```

The first matching transition applies. Conditions such as `rounds_left`
and actions such as `count_round` are
[Python in the flow package](../src/ki_dev/flow_ops/review/model.py).
[python-statemachine](https://python-statemachine.readthedocs.io/) runs
the state machine.

</details>

**Custom flows:** Define roles and transitions in TOML and domain
operations in Python. Load a package directory through `KI_DEV_FLOW_PATH`.
[Create a package](ablaufpakete.en.md#first-run-of-your-own)

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Event log

ki-dev stores transitions and intermediate results in the run directory.
This lets you trace, for example, why a task returned to the implementer.

Agent commands retain the legacy executor until ige.6.4.13.
Line 16 of a [recorded demo run](beispiele/demo-lauf.events.jsonl)
shows this transition, reduced here to the relevant fields:

```json
{"state": "controller_step", "event": "fix",
 "target": "worker_step_prepare", "adapter": "mock"}
```

The review (`controller_step`) returned `fix`; ki-dev moves to preparing
the next implementation round (`worker_step_prepare`).
[All log fields](ausfuehrer.de.md#ereignisprotokoll-je-übergang) (German) ·
[Session snapshots](session.de.md) (German)

<details>
<summary>Implement flow as a state diagram</summary>

Generated by `ki-dev flow show implement --without-escalations`.
This view omits limit and safety halts.

<!-- ki-dev flow show implement --without-escalations -->
```mermaid
stateDiagram-v2
    direction LR
    state "implement.review" as implement__review
    state "implement.correction" as implement__correction
    state "implement.decision" as implement__decision
    state "implement.blocked" as implement__blocked
    state "implement.preflight" as implement__preflight
    state "implement.final_checks" as implement__final_checks
    state "implement.freeze" as implement__freeze
    state "implement.finalize_history" as implement__finalize_history
    state "implement.verify" as implement__verify
    state "implement.integrate" as implement__integrate
    state "implement.verify_drift" as implement__verify_drift
    state "implement.rebase" as implement__rebase
    state "implement.rebase_checks" as implement__rebase_checks
    [*] --> implement
    implement__blocked --> finished: accept
    implement__blocked --> implement: correct / count_round, count_attempt, reset_failed_corrections, authorize_write
    implement --> implement__blocked: blocked
    implement__correction --> implement__blocked: blocked
    implement --> implement: hold [write_authorized] / clear_write_authorization
    implement --> implement: hold [!write_authorized, attempts_left] / count_attempt
    implement__review --> implement__correction: fix [rounds_left, attempts_left] / note_verdict, count_round, count_failed_correction, count_attempt
    implement__review --> implement__decision: answer
    implement --> implement: answer / count_attempt
    implement__review --> source: source / note_verdict
    implement__review --> implement__decision: decision / note_verdict
    implement__decision --> finished: accept
    implement__decision --> implement__correction: correct / count_round, count_attempt, reset_failed_corrections
    implement__decision --> source: source
    implement --> implement__preflight: done
    implement__correction --> implement__preflight: done
    implement__preflight --> implement__review: checks_passed
    implement__preflight --> implement__review: checks_partial
    implement__preflight --> implement__correction: checks_empty [rounds_left, attempts_left] / count_round, count_attempt
    implement__preflight --> implement__correction: answer / count_attempt
    implement__preflight --> implement__correction: checks_failed [attempts_left] / count_attempt
    implement__review --> implement__freeze: PASS [full_checks] / note_verdict
    implement__review --> implement__final_checks: PASS [checks_deferred] / note_verdict
    implement__final_checks --> implement__freeze: checks_passed
    implement__final_checks --> implement__review: checks_partial
    implement__final_checks --> implement__correction: checks_failed [attempts_left] / count_attempt
    implement__final_checks --> implement__correction: checks_empty [rounds_left, attempts_left] / count_round, count_attempt
    implement__final_checks --> implement__correction: answer / count_attempt
    implement__freeze --> implement__finalize_history: frozen [!beads_accepted]
    implement__freeze --> implement__preflight: frozen [run_bead_changed] / clear_beads_changes
    implement__freeze --> implement__freeze: frozen [beads_accepted, !run_bead_changed] / clear_beads_changes
    implement__freeze --> error: finalization_error
    implement__finalize_history --> implement__verify: history_finalized
    implement__finalize_history --> error: finalization_error
    implement__verify --> implement__integrate: final_ok
    implement__verify --> error: finalization_error
    implement__integrate --> finished: integrated
    implement__integrate --> error: finalization_error
    implement__verify_drift --> implement__rebase: reverify / note_reverify
    implement__rebase --> implement__rebase_checks: rebased
    implement__rebase --> implement__preflight: rebased_overlap
    implement__rebase --> error: finalization_error
    implement__rebase_checks --> implement__freeze: checks_passed [full_checks]
    implement__decision --> implement__freeze: approve [full_checks]
    implement__decision --> implement__final_checks: approve [checks_deferred]
    source --> finished: imported
    finished --> [*]
    error --> [*]
```

</details>

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Architecture

**Flow → runner → operation → executor:** The flow defines the next step;
the runner executes it and saves the result. An operation does the work,
such as handing a task to an agent session through an executor.

The boxes show this control structure. Rows marked **Package** and
**Scaffold** show where code belongs: domain logic in the flow package,
shared mechanics in the scaffold. A [layer test](../tests/test_schichten.py)
checks that the shared core knows no flow or role names.

<!-- architecture-sketch -->
```text
 ◇ bead graph walk   picks the next issue; a human does it today
 ◇ flow chain        joins flows; by hand today

┌─ flow ──────────────────────────────────────────────┐
│ package   states, edges, roles, one op per state    │  rules
│           guards, actions: Python, run data only    │
│ scaffold  patterns: review pattern and variants     │
└─────────────────────────┬───────────────────────▲───┘
                          │ op of the state       │ event
┌─ runner ────────────────▼───────────────────────┴───┐
│ scaffold  run.toml: halt, retries, safety           │  step 4
│           guards: measured value against limit      │
└─────────────────────────┬───────────────────────▲───┘
                          │ starts the op         │ result
┌─ effect ────────────────▼───────────────────────┴───┐
│ package   own ops, role templates                   │
│ scaffold  ops catalog: preflight, git wrap-up       │
│           handoff: template + blocks from bead      │
└─────────────────────────┬───────────────────────▲───┘
                          │ handoff               │ answer
┌─ executor ──────────────▼───────────────────────┴───┐
│ scaffold  claude · codex · manual · inbox · mock    │  step 4
│           measures context, quota, budget           │
└─────────────────────────┬───────────────────────▲───┘
                          ▼                       │
                       agent or human ────────────┘

 input per run: task (step 2) · chosen with it: profile (step 3)
```

| Layer | Sources |
|---|---|
| Flow | [implement.toml](../src/ki_dev/flow/implement.toml), [review pattern](../src/ki_dev/flow/patterns/review.toml) |
| Runner | [run.toml](../src/ki_dev/runner/run.toml) |
| Effect | [Review-pattern ops](../src/ki_dev/flow_ops/review), [shared ops](../src/ki_dev/ops), [handoffs](ablaufpakete.de.md#parametrisierte-übergaben) |
| Executor | [Connections and measurements](../src/ki_dev/adapter/executors.toml) |

The sketch shows the V1 architecture as
[agreed](ausfuehrer-luecken.de.md#schichten-und-orte); ◇ means planned.
Also missing until V1: `implement` runs through its own runner today
instead of the shared runner ([status](../README.en.md#status)).
<!-- bead: ige.6.4.13 5ch.4 cak -->

| Term | Job in the example |
|---|---|
| Role | Task and permissions defined by the flow; in `implement`, `worker` implements and `review` reviews. The profile assigns both and may only restrict permissions; the only exception is `host` ([profile and start, German](ausfuehrer.de.md#profil-und-start)). |
| Operation (Op) | Does work such as review or Git finalization; returns an event. |
| Guard / action | Reads / changes run data at a transition, such as the round counter. |
| Human | Carries handoffs with `manual`; decides at a decision halt. |

[Package format and bindings](ablaufpakete.de.md) ·
[Runner, profiles and executors](ausfuehrer.de.md) (German)

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Design decision

See the [design decision](entwurfsentscheidung.en.md).

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Another example: planning

`map` turns a collection of notes into requirements:

1. An agent maps the notes.
2. A reviewer checks completeness and links to sources.
3. `fix` leads to correction; `PASS` ends the flow.

`map`, `graph` and `materialize` share a
[review pattern](../src/ki_dev/flow/patterns/review.toml).
`map` assigns its roles as follows
([`map.toml`](../src/ki_dev/flow/map.toml), abridged):

```toml
pattern_catalog = ["ki_dev:review"]   # shared pattern and ops
start = "map"

[[phase]]
id = "map"
use = "write_review"                  # writing and review
next = "finished"

[phase.role]                          # map turns to flow roles
write = "worker"
review = "review"
correction = "worker"
```

`map` runs on its own through `ki-dev -f map start` and `resume`
([status](../README.en.md#status)).

<details>
<summary>Map flow as a state diagram</summary>

Generated by `ki-dev flow show map`.

<!-- ki-dev flow show map -->
```mermaid
stateDiagram-v2
    direction LR
    state "map.review" as map__review
    state "map.correction" as map__correction
    state "map.decision" as map__decision
    state "map.blocked" as map__blocked
    [*] --> map
    map__blocked --> finished: accept
    map__blocked --> map: correct / count_round, count_attempt, reset_failed_corrections, authorize_write
    map --> map__blocked: blocked
    map__correction --> map__blocked: blocked
    map --> map: hold [write_authorized] / clear_write_authorization
    map --> map: hold [!write_authorized, !attempts_left]
    map --> map: hold [!write_authorized, attempts_left] / count_attempt
    map__review --> map__review: fix [changes_refused] / note_verdict, note_changes_refused
    map__review --> map__review: fix [stagnation] / note_verdict, note_stagnation
    map__review --> map__review: fix [!rounds_left] / note_verdict
    map__review --> map__review: fix [rounds_left, !attempts_left] / note_verdict
    map__review --> map__correction: fix [rounds_left, attempts_left] / note_verdict, count_round, count_failed_correction, count_attempt
    map__review --> map__decision: answer
    map --> map: answer / count_attempt
    map__review --> source: source / note_verdict
    map__review --> map__decision: decision / note_verdict
    map__decision --> finished: accept
    map__decision --> map__correction: correct / count_round, count_attempt, reset_failed_corrections
    map__decision --> source: source
    map --> map__review: done
    map__correction --> map__review: done
    map__review --> finished: PASS / note_verdict
    source --> finished: imported
    finished --> [*]
```

</details>

The [diagram check](../tests/test_flow_diagram.py) compares both state
diagrams with their TOML sources.

<p align="right"><a href="#contents">↑ Back to contents</a></p>

## Runtime installation for development runs

<!-- readme-script: readme-scripts/en/2-runtime.sh -->
To develop ki-dev with ki-dev, install it apart from the source tree,
also in the folder `ki-dev`; finish running jobs before an update
([details, German](self-development.de.md)).

```bash
make setup-runtime                    # venv + ~/.local/bin/ki-dev
export PATH="$HOME/.local/bin:$PATH"
ki-dev --help
```

<p align="right"><sub>✓ Run in an empty container · <a href="../tests/readme/test_2_runtime.sh">test</a></sub></p>
<!-- /readme-script -->
