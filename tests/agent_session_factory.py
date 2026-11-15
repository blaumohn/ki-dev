"""Explizit budgetierter Sitzungsaufbau für Runner-Tests."""

from ki_dev.adapter.agent import AgentSession
from ki_dev.adapter.executors.contract import TurnBudget
from ki_dev.runner.limits import ROLE_DEFAULTS

_BUDGET = TurnBudget(**ROLE_DEFAULTS)


def agent_session(*args, budget=_BUDGET, **kwargs):
    return AgentSession(
        *args,
        budget=budget,
        **kwargs,
    )
