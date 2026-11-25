[← README](../README.en.md#how-it-came-about) · [Deutsch](entstehung.de.md)

# How ki-dev came about

Coding agents implemented and reviewed ki-dev. This page shows what came
from the human: the observation, the decision and the commit that
followed. The sentences come from the working sessions of
[@blaumohn](https://github.com/blaumohn) with the agents, translated
from German and shortened; no sentence is added.

- [The idea](#the-idea)
- [The start: a flow run by hand](#the-start-a-flow-run-by-hand)
- [Observation, decision, commit](#observation-decision-commit)
- [Why not Gas City](#why-not-gas-city)
- [Who did what](#who-did-what)
- [What went wrong](#what-went-wrong)
- [Open](#open)

## The idea

> “With a project management graph, roles and flows, a state machine can give a model its context.”
>
> — blaumohn, 20.11.2026, translated from German

> “When the goal lies in a forest of information, the effort needed to understand the goal is very large and even impossible: too much noise over the signal.”
>
> — blaumohn, 20.11.2026, translated from German

> “The idea is a model of the procedure: from it you can give the projection that a model needs.”
>
> — blaumohn, 20.11.2026, translated from German

ki-dev holds the working procedure as a state machine. From it, each
agent gets only the part for its step: the task, its role, the state of
the flow. This means more than a limit for small accounts.

## The start: a flow run by hand

The first plan of 27.08.2026 combined existing tools:
[Beads](https://github.com/gastownhall/beads) for the tasks,
[Ralphex](https://github.com/umputun/ralphex) for implementation and
review. The planning session for it revealed the actual subject:

> “After that there is an alignment loop between this agent and a writing agent, an agent with lower capability. This alignment loop can normally be automated completely.”
>
> — blaumohn, 27.08.2026, translated from German

On 28.08. he played this loop by hand, before any code existed: a
control session checked, a writing session wrote, he carried the outputs
back and forth. Eight writing steps ran to `PASS`; the final check first
reported `NEEDS_DECISION` and, after his decision, `PASS`.

> “I run a control flow by hand: I copy the transcript into a new session and its output to a writing agent.”
>
> — blaumohn, 28.08.2026, translated from German

Three decisions of that day still hold:

| Decision | Wording of 28.08.2026, translated | Today |
|---|---|---|
| Context per step | “The writing agent only needs a short-lived context: the repo or a part of it and the relevant hints. Maybe exactly that should be a parameter of the controller.” | [Handoff](../README.en.md#give-the-context-per-step) per role and state |
| Formal model | “No hidden parts that are missing from the model but needed. The model should perhaps distinguish: events, states and actions.” | Flows as a [statechart in TOML](vertiefung.en.md#flow-rules) |
| Halt as part of the machine | “`ESCALATE` is an action; then this answer: an event? Does that not need a formalisation in the state-machine model?” | [Halt and `resume`](beispiele/halt-bei-widerspruch.en.md#5-decide) |

On 31.08. he decided to run implementation and review in his own state
machine instead of Ralphex; on 01.09. the basis of the own loop was in
the repo
([`2d03da1`](https://github.com/blaumohn/ki-dev/commit/2d03da1)).

> “What matters is the automated loop: no human courier for messages between controller and worker agents. That is the first-order approximation.”
>
> — blaumohn, 03.09.2026, translated from German

## Observation, decision, commit

| Date | Wording, translated | In the repo |
|---|---|---|
| 03.09. | “A task should contain only what is needed for the implementation.” | Length limits for the fields of a task ([PR to Beads](https://github.com/gastownhall/beads/pull/6902), end of September) |
| 08.09. | “A planning session has no complete transcript after compaction: 80 % of the planning is rubbish.” | Tasks and docs hold the current state, history lives in Git; the [flattening](#open) is still missing |
| 16.09. | “80 % of the tokens for five hours in half an hour: that is a token thrower. No proportion between result and consumption.” | Limits for the run, six hours later ([`0a89b28`](https://github.com/blaumohn/ki-dev/commit/0a89b28)); today a usage guard before every call |
| 19.09. | “Agents do not stop on their own in such cases; they just try more routes: high token consumption.” | An obstacle is a valid answer (`blocked`) and leads to a halt |
| 22.09. | “Isn't that overkill? Who exactly ordered this?” | Criteria in the task, reviewer in a separate session, tests as a gate before `main` |
| 05.10. | Three layers: “workflow layer, loop-mechanics layer, agent adapters.” | First state table of a flow in TOML, the same evening ([`9ee96b7`](https://github.com/blaumohn/ki-dev/commit/9ee96b7)) |
| 07.10. | “`ki-dev loop` is completely wrong: its modules must be split into executor and flow layer. That is not throwing the source away, it is restructuring.” | Flow, executor and adapters separated, six hours later ([`fde7647`](https://github.com/blaumohn/ki-dev/commit/fde7647)) |
| 07.10. | “The human is exactly an adapter.” | Every role can be filled by hand or with scripted answers; that is how [`make beispiel`](../README.en.md#2-example-without-agents) runs |
| 17.10. | “You do not build a flow for one particular task. You build flows to model working procedures.” | The example package [`implement_recheck`](../workflows/implement_recheck/implement_recheck.toml) knows no task; task and profile are inputs |
| 27.10. | “ki-dev is a flow factory, not an AI flow.” | Example as a pair of tasks: one solvable, one contradictory ([`aa838a7`](https://github.com/blaumohn/ki-dev/commit/aa838a7)) |
| 12.11. | “ki-dev can be used by an agent, just as by a human, to manage a flow.” | Restructuring into framework and flow packages as runs of ki-dev ([count](../README.en.md#ki-dev-on-itself)) |

## Why not Gas City

At the end of September, after his PR to Beads, he looked at
[Gas City](https://github.com/gastownhall/gascity) and for two days
considered building ki-dev on it or giving up his own executor.

> “Gas City already implements what I had only seen. But I realised that for me, with two basic accounts, it is no V1: the supervision runs in real time.”
>
> — blaumohn, 29.09.2026, translated from German

> “Gas City lives on Beads; ki-dev orchestrates the sessions directly and synchronously. With the planned usage metering, ki-dev will model and control the token consumption of the agents.”
>
> — blaumohn, 30.09.2026, translated from German

He stayed with ki-dev and took the layers from the comparison:

> “The comparison with Gas City shows exactly this: the real system boundaries are there, and if you build the system coherently, you get a stronger program.”
>
> — blaumohn, 05.10.2026, translated from German

## Who did what

As of 25.11.2026 (`070b847`). The commit counts start on 27.08.2026 (UTC).

| What | Number | Counting command |
|---|---|---|
| Commits | 655 | `git rev-list --count --since=2026-08-27T00:00:00Z 070b847` |
| of these with a Claude model as co-author | 322 | `git rev-list --count --since=2026-08-27T00:00:00Z --grep='^Co-Authored-By: Claude' 070b847` |

Of these, 210 commits came from ki-dev runs.

```bash
git log 070b847 --since=2026-08-27T00:00:00Z --format=%cs --extended-regexp \
  '--grep=^Generated-by: ki-dev( |$)' | wc -l
```

With `--since=2026-11-12T00:00:00Z`, the same command counts 207 commits.
The [README table](../README.en.md#ki-dev-on-itself) uses this shorter period.

The tracked Python files contain 30,993 lines in `src/` and 55,607 lines
in `tests/`. The command prints the totals in that order.

```bash
for dir in src tests; do
  git ls-tree -r --name-only -z 070b847 -- "$dir" |
    while IFS= read -r -d '' path; do
      case "$path" in
        *.py) git show "070b847:$path" ;;
      esac
    done | wc -l
done
```

- **Human:** the observations on the runs and the decisions on this
  page: states, layers, role permissions, limits; also the requirements
  for tasks and docs, and acceptance.
- **Agents:** code, tests, docs and the cut of the individual tasks;
  also proposals when he asked for them. The review questions, for
  example, were proposed by an agent on 02.11.; he required them to
  become fixed fields of the answer.
- **Since 12.11.** a manager agent has been running the runs of the
  restructuring, using ki-dev through the same commands as a human.

## What went wrong

- **Consumption:** on 16.09. the first run of the loop used 80 % of the
  five-hour quota in half an hour. Cause and limits are in
  [`0a89b28`](https://github.com/blaumohn/ki-dev/commit/0a89b28).
- **Library:** LangGraph replaced the first state machine on 15.09.
  ([`7f1769b`](https://github.com/blaumohn/ki-dev/commit/7f1769b)) and
  was removed again on 11.10.
  ([`b79b834`](https://github.com/blaumohn/ki-dev/commit/b79b834)), when
  the flows became data.
- **`PASS` with defects:** on 02.11. he had a run rechecked that had
  gone to `main` with green tests and `PASS`. Three defects remained
  ([`75bb1d5`](https://github.com/blaumohn/ki-dev/commit/75bb1d5)); the
  review questions were added the same day
  ([`7e394f9`](https://github.com/blaumohn/ki-dev/commit/7e394f9)).
- **Docs:** texts written by agents grew with every addition. Since
  08.10. the commands of the README come from scripts that a test runs
  in an empty container.

## Open

- **Flattening:** a long planning session is to become a state without
  history. The flow for it is designed but not built.

  > “I believe flattening the planning is the key: without it you simply lose what you have built and need ever more capacity for incremental additions.”
  >
  > — blaumohn, 29.09.2026, translated from German

- **Effect:** whether a flow yields better results than a single
  session has not been measured (plan, in German:
  [wirksamkeitsmessung.de.md](wirksamkeitsmessung.de.md)).
