[← README](../README.en.md#ki-dev-on-itself) · [Deutsch](verwalter.de.md)

# Manager

ki-dev executes **one run for one task**. Which task comes next,
whether it is small enough and how a halt is decided sits one layer
above: with the manager (German: Verwalter).

| Who manages | Where |
|---|---|
| a human | in the README examples and in any new repository |
| an agent session (Claude Opus) | in ki-dev's own restructuring since 12.11.2026 |
| code (◇ planned) | bead graph traversal and flow chain ([architecture](vertiefung.en.md#architecture)) |

ki-dev does not know this role. The manager uses the same command line
as a human.

## One round of the manager agent

```text
bd ready                        next ready task in the graph
bd show ID                      read the task; too large: cut it deeper
read the quota                  not enough: wait until the window ends
write the profile               model per role, tests, limits by size
ki-dev -f implement start ID    the run writes, tests and reviews
ki-dev -f implement resume RUN  answer a halt (--answer)
write one log line              then the next task
```

## Rules set by the human

The session starts from a start file. Its rules, in substance:

- **The runs write the code.** The manager writes tasks, profiles,
  check commands and its own state. Exception: a small defect in ki-dev
  that blocks the run; then fix it directly, with a test, and name it
  in the log.
- **Improve instead of working around.** If ki-dev lacks something, a
  task is created and a run implements it.
- **One run at a time;** no agents outside ki-dev.
- **Failed twice:** no third run. The task is cut deeper.
- **State lives in files, not in the conversation:** a state file of at
  most 5,000 characters and one log line per run (model, duration,
  calls, quota before and after, result, interventions).
- **Context limit:** above 20 % context the session starts no new runs
  and writes the handover for the next session.
- **Not allowed:** `git push`, changes to `main`, deleting tests or
  docs, changing the project's rules.

The rules fix the limits of a run by the size of the task:

| Size | Implementer | per call | per run |
|---|---|---|---|
| small | Claude Sonnet, effort `medium` | 1.5 USD, 40 turns | 5 USD |
| medium | Claude Opus, effort `high` | 5 USD, 80 turns | 15 USD |

If a call costs clearly more, that is a finding about how the task was
cut; the limit is not raised.

## What stays with the human

Goals, rules and acceptance; the choice of guidelines per role; the
wording of the problem statements in the README; pushing.

## Limits

- **Rules in prose:** the manager agent follows a text and can miss it.
  That is why bead graph traversal and the flow chain are planned as
  code.
- **Not in the repository:** start file, state file and log stay with
  the author. What can be checked here are the commits of the runs
  ([ki-dev on itself](../README.en.md#ki-dev-on-itself)).
- **Session change:** a session ends at its context limit. Today the
  human starts the next one; a flow for this is in progress.
