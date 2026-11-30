from pathlib import Path

from dormmeal.agent import DormMealAgent
from dormmeal.models import Constraints
from dormmeal.relaxer import describe, suggest_relaxations
from dormmeal.tools import load_catalog_csv

CATALOG = load_catalog_csv(Path(__file__).resolve().parent.parent / "data" / "catalog.csv")


def test_impossible_budget_gets_a_budget_suggestion():
    c = Constraints(weekly_budget_krw=10000, equipment=["microwave"])
    opts = suggest_relaxations(CATALOG, c)
    assert opts and opts[0].change.startswith("+")
    assert 10000 < opts[0].constraints.weekly_budget_krw <= 50000


def test_relaxations_never_drop_allergies_or_diet():
    c = Constraints(weekly_budget_krw=75000, equipment=[], allergies=["soy", "fish"], diet="vegetarian",
                    stores=["CU", "GS25", "Emart24"])
    for r in suggest_relaxations(CATALOG, c):
        assert set(r.constraints.allergies) == {"soy", "fish"}
        assert r.constraints.diet == c.diet


def test_agent_message_lists_the_options():
    agent = DormMealAgent(CATALOG, use_llm=False, time_limit_s=5)
    s = agent.plan(constraints=Constraints(weekly_budget_krw=10000, equipment=["microwave"]))
    assert s.status == "infeasible" and s.relaxations
    assert "smallest change first" in s.message


def test_describe_without_options():
    assert "never relaxed" in describe([])
