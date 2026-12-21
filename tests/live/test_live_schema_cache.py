"""Echte Claude-Sitzung liest nach einem Zustandswechsel den Cache.

Zwei Zustände einer Rolle haben verschiedene Antwortfelder; beide
Aufrufe tragen das gemeinsame Schema (ki-dev-ablauf-vevm). Zwei
Agentenaufrufe.
"""

import json

import pytest

from ki_dev.adapter.executors import (
    Access,
    ClaudeCliAdapter,
    Effort,
    TurnRequest,
)
from ki_dev.adapter.executors.contract import TurnBudget
from ki_dev.flow.model import load_flow_file
from ki_dev.handoff.package import load_package_ops
from ki_dev.runner.call_schema import call_schema
from tests.live.support import MODELS, require_claude_access
from tests.live.test_live_subagents import _use_only
from tests.test_call_schema import two_states as two_states
from tests.test_flow_package_external import (
    external_package as external_package,
)
from tests.test_flow_package_external import (
    payload_package as payload_package,
)

pytestmark = pytest.mark.live

# Lang genug, dass der Anbieter die Sitzung überhaupt cacht.
NUMBERS = " ".join(map(str, range(1, 1501)))


def test_next_state_reads_the_cache_of_the_session(
    two_states, tmp_path, live_env, monkeypatch
):
    flow = load_flow_file(two_states)
    schemas = load_package_ops(flow).output_schemas
    assert schemas["read"] != schemas["check"]
    _use_only(live_env, monkeypatch)
    require_claude_access(live_env)
    adapter = ClaudeCliAdapter(
        environ=live_env, quota_dir=tmp_path / "quota"
    )

    def ask(state, session_id, task):
        own = json.dumps(schemas[state], ensure_ascii=False)
        turn = adapter.send_turn(TurnRequest(
            session_id=session_id,
            message=f"{task}\n\nFür diese Antwort gilt nur dieses "
                    f"Schema:\n{own}\n",
            model=MODELS["claude"],
            effort=Effort.LOW,
            workdir=tmp_path,
            budget=TurnBudget(max_turns=3, max_budget_usd=0.2),
            access=Access.READ,
            output_schema=call_schema(
                flow, schemas, state,
                join_fields=adapter.answer_schema_cached,
            ),
        ))
        assert turn.ok, turn.error
        return turn

    first = ask("read", None, f"Wie viele Zahlen sind das? {NUMBERS}")
    second = ask("check", first.session_id, "Nenne die Zahl als Wort.")

    written = first.usage["cache_creation_input_tokens"]
    assert written > 0
    assert second.usage["cache_read_input_tokens"] >= 0.9 * written
    # Mehrere Modellanfragen eines Aufrufs läsen auch den eben erst
    # neu geschriebenen Cache; dann wäre hier alles neu geschrieben.
    assert second.usage["cache_creation_input_tokens"] < written
