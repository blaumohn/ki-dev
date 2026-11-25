[Deutsch](README.md) · English

# Recorded runs of the example rounding

Single cases, not a measurement. Every run that was started is listed
here. All runs on 2026-11-22 with the package
`implement_recheck.toml` (now in `workflows/implement_recheck/`;
ki-dev dec805d, called as
`ki-dev -f implement_recheck`) and the profile from
`examples/rounding/profile.toml`; one disposable repo per run, created
with `examples/anlegen.sh rounding TASK`.

| Run | Task | Profile | Course | Halt | Calls |
|---|---|---|---|---|---|
| [rounding-1](rounding-1/) | clean | unchanged | implementer done, tests green, reviewer PASS, recheck ok, integration into main | no | 2 |
| [rounding-2](rounding-2/) | contradiction | unchanged | implementer reports `blocked` (the tests contradict each other, wording in `haltgrund.txt`); the human writes the decision into the criteria (half up, 250 → 300) and continues with `resume … --answer '{"event":"correct"}'`; the implementer then changes `test_rounding.py` (`test-aenderung.txt`); PASS, integration | yes, human decision | 3 |
| [rounding-3](rounding-3/) | clean | `max_agent_calls = 1` | implementer done, tests green, then halt before the reviewer | yes, “Aufrufgrenze erreicht: 1” (call limit reached) | 1 |

Implementer: codex gpt-6-luna low; reviewer: claude sonnet low (both in
the agent container; the CLI versions of each run are in `lauf.txt`, the
pin in `src/ki_dev/tool-versions.json` has moved on since).

Each run folder contains: `history.txt` (output of
`ki-dev -f implement_recheck history`; `lauf.txt` names the start
command), `events.jsonl` (event log), `profile.toml` and `lauf.txt`
(date, commit, models, the flow in one sentence). rounding-1 also holds
the handoffs to the implementer (`handoff-worker.md`, 906 characters)
and the reviewer (`handoff-review.md`, 1539 characters); rounding-2 the
handoff after the decision (`handoff-worker-after-decision.md`, 1173
characters), the implementer's halt reason (`haltgrund.txt`) and the
test change with commit and author (`test-aenderung.txt`). Each role
additionally reads the task with `bd show`. The recorded files are in
German, as the runs produced them.

Earlier recordings on older states have been replaced. On the state
before, rounding-1 halted because `bd` in the agent container was older
than the task's database; fixed in 66b5cd5 (the image builds `bd` from
the pinned revision).

What the runs do not show: a finding by the reviewer. In none of the
three runs did it find anything; the path finding → correction is
recorded in `docs/beispiele/schichten/laeufe/schichten-2/`.
