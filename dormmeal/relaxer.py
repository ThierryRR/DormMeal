"""Relaxer: when no plan is possible, find the smallest changes that make one possible.

Budget: the cheapest possible plan (cost only, no budget limit) gives the smallest budget that
works, and the plan closest to the nutrition targets gives the budget for a healthy week. Other
changes are tried in order of how much they ask of the student: more repeats of the same product,
one more piece of equipment, all four stores, one fewer meal per day; each is checked with a short
optimizer run. Allergies, diet and dislikes are never relaxed: they are safety or preference rules.
"""
from dataclasses import dataclass
from typing import Optional

from .models import Constraints, Equipment, Meal, Store
from .optimizer import optimize
from .tools import compute_totals
from .verifier import verify

RELAX_TIME_S = 3.0     # each "would this change make a plan possible?" check
BUDGET_TIME_S = 5.0    # each budget computation


@dataclass
class Relaxation:
    change: str            # what the student would change, e.g. "+5,000 KRW (55,000 KRW per week)"
    constraints: Constraints
    days_below_target: int


def _try(catalog, c: Constraints, locked) -> Optional[int]:
    r = optimize(catalog, c, locked=locked, time_limit_s=RELAX_TIME_S)
    if r.plan is None:
        return None
    res = verify(r.plan, catalog, c)
    return len({v.detail.split(":")[0] for v in res.violations if v.rule == "nutrition"})


def suggest_relaxations(catalog, c: Constraints, locked: Optional[list[Meal]] = None,
                        max_options: int = 3) -> list[Relaxation]:
    catalog = list(catalog)
    found: list[Relaxation] = []
    # budget: the cheapest possible plan (cost only) gives the smallest budget that works; the plan
    # closest to the nutrition targets gives the budget for a healthy week
    for w, why in ((0, "smallest budget for any plan"), (None, "budget for the plan closest to every target")):
        kw = {} if w is None else {"w_nutrition": w}
        r = optimize(catalog, c, locked=locked, time_limit_s=BUDGET_TIME_S, enforce_budget=False, **kw)
        if r.plan is None:
            continue
        need = -(-compute_totals(r.plan, catalog).total_cost_krw // 1000) * 1000
        if need <= c.weekly_budget_krw or any(f.constraints.weekly_budget_krw == need for f in found):
            continue
        c2 = c.model_copy(update={"weekly_budget_krw": need})
        res = verify(r.plan, catalog, c2)
        days = len({v.detail.split(":")[0] for v in res.violations if v.rule == "nutrition"})
        found.append(Relaxation(f"+{need - c.weekly_budget_krw:,} KRW ({need:,} KRW per week, {why})", c2, days))
    tries: list[tuple[str, Constraints]] = []
    if c.max_repeats_per_product < 5:
        tries.append(("allow the same product in up to 5 meals a week",
                      c.model_copy(update={"max_repeats_per_product": 5})))
    for eq in Equipment:
        if eq not in c.equipment:
            tries.append((f"get access to a {eq.value}", c.model_copy(update={"equipment": list(c.equipment) + [eq]})))
    if set(c.stores) != set(Store):
        tries.append(("shop at all four chains", c.model_copy(update={"stores": list(Store)})))
    if c.meals_per_day > 1:
        tries.append((f"plan {c.meals_per_day - 1} meals a day instead of {c.meals_per_day}",
                      c.model_copy(update={"meals_per_day": c.meals_per_day - 1})))

    for change, c2 in tries:
        if len(found) >= max_options:
            break
        days = _try(catalog, c2, locked)
        if days is not None:
            found.append(Relaxation(change, c2, days))
    return found


def describe(relaxations: list[Relaxation]) -> str:
    if not relaxations:
        return ("No small change makes a plan possible; your allergies and diet are never relaxed. "
                "Try a much higher budget or more equipment.")
    lines = ["What would make a plan possible (smallest change first):"]
    for r in relaxations:
        nut = "meets every daily target" if r.days_below_target == 0 else \
              f"{r.days_below_target} day(s) below a nutrition target"
        lines.append(f"- {r.change}: a plan exists ({nut}).")
    return "\n".join(lines)
