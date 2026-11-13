[← Guide](vertiefung.en.md)

# Design decision

**Reviewing the result and choosing the next step are separate decisions.**
A model judges the work; ki-dev checks the answer format and applies the
configured transitions and round limits. The
[`fix` loop](vertiefung.en.md#flow-rules) shows this division.

Three works support this design:

- [MAST](https://arxiv.org/html/2503.13657v3) describes premature termination
  and missing or incorrect verification among failures in multi-agent
  systems. ki-dev makes review and correction explicit steps of the
  flow.
- [Anthropic's workflow approach](https://www.anthropic.com/engineering/building-effective-agents)
  makes a similar distinction between fixed code paths and model work.
  In ki-dev, the path is defined in TOML. Choosing the next step therefore
  needs no separate model call.
- [ImpossibleBench](https://arxiv.org/abs/2510.20270) (ICLR 2026) shows
  that coding agents often make contradictory tests pass through
  shortcuts, less often when they can hand over to a human, and that
  model-based monitors find such shortcuts in small tasks more reliably
  than in large ones. ki-dev's counterparts are the test gate, the
  `decision` halt and the review in its own session.

These works are the reasons for the design. How strongly it works in
ki-dev and what it costs in tokens is the subject of the
[effectiveness measurement](wirksamkeitsmessung.de.md) (plan, German).
