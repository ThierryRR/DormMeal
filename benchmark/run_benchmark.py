"""Benchmark: four planners on the same seeded scenarios, all scored by the same Verifier.

1. LLM-only: the LLM gets the whole catalog as text and the rules, and returns a JSON plan.
2. LLM + retrieval: the LLM gets only the products that `search_catalog` says are safe for the user
   (allergens, diet, equipment, stores already filtered).
3. LLM + retrieval + Verifier loop (ablation: DormMeal without the solver): as 2, then the Verifier's
   violations are sent back and the LLM may correct its plan up to 2 times (3 attempts in total).
4. DormMeal: catalog search + CP-SAT optimizer + Verifier.

Usage:
  python benchmark/run_benchmark.py                 # all planners (needs GEMINI_API_KEY)
  python benchmark/run_benchmark.py --skip-llm      # DormMeal only
  python benchmark/run_benchmark.py --n 30 --time-limit 20

Writes benchmark/results.json and benchmark/RESULTS.md.
"""
import argparse
import json
import random
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dormmeal import llm  # noqa: E402
from dormmeal.models import Constraints, MealPlan, active_slots  # noqa: E402
from dormmeal.optimizer import optimize  # noqa: E402
from dormmeal.tools import load_catalog_csv, search_for_constraints  # noqa: E402
from dormmeal.verifier import verify  # noqa: E402

CATALOG = load_catalog_csv(ROOT / "data" / "catalog.csv")
BY_ID = {p.product_id: p for p in CATALOG}
ALLERGENS = ["egg", "soy", "wheat", "milk", "fish", "pork", "beef", "chicken", "nuts"]
EQUIPMENT_SETS = [[], ["microwave"], ["kettle"], ["microwave", "fridge"], ["microwave", "kettle", "fridge"]]


def scenarios(n: int, seed: int = 42) -> list[Constraints]:
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        out.append(Constraints(
            weekly_budget_krw=rng.choice([35000, 45000, 55000, 65000, 75000, 90000]),
            meals_per_day=rng.choice([2, 3, 3]),
            equipment=rng.choice(EQUIPMENT_SETS),
            allergies=rng.sample(ALLERGENS, rng.choice([0, 0, 1, 2])),
            diet=rng.choice(["none", "none", "none", "vegetarian"]),
            stores=rng.choice([["CU", "GS25", "Emart24"], ["CU", "GS25", "Emart24"], ["GS25"], ["CU", "Emart24"]]),
        ))
    return out


def catalog_text(products=None) -> str:
    head = "id|name|store|category|price|promo|kcal|protein|sodium|allergens|diet|requires"
    rows = [f"{p.product_id}|{p.name_en}|{p.store.value}|{p.category}|{p.price_krw}|{p.promo_type.value}|"
            f"{p.kcal:.0f}|{p.protein_g:.0f}|{p.sodium_mg:.0f}|{';'.join(p.allergens)}|"
            f"{';'.join(d.value for d in p.diet_tags)}|{';'.join(e.value for e in p.requires)}"
            for p in (CATALOG if products is None else products)]
    return head + "\n" + "\n".join(rows)


def chat_retry(messages):
    for attempt in range(5):
        try:
            return llm.chat(messages, temperature=0)
        except Exception as e:   # rate limit or overload: wait and try again
            if attempt == 4 or not any(code in str(e) for code in ("429", "503", "500", "timed out", "Timeout")):
                raise
            time.sleep(15 * (attempt + 1))


LLM_PROMPT = """You are a meal planner. Build a 7-day plan using ONLY products from this catalog.
{catalog}

Rules:
- Weekly budget: {budget} KRW. Promotions apply to the weekly quantity of a product:
  1+1 -> pay ceil(q/2) units, 2+1 -> pay q - floor(q/3) units.
- Meals per day: {meals} (slots: {slots}); days 1-7. Each meal has 1-3 products.
- Never use a product containing these allergens: {allergies}.
- Only products whose 'requires' equipment is available: {equipment}.
- Diet: {diet} (if vegetarian, only products tagged vegetarian).
- Stores allowed: {stores}.
- A product may appear in at most {repeats} meals per week.
- Per day (for 3 meals; scale by meals/3): {kmin}-{kmax} kcal, at least {prot} g protein, at most {sod} mg sodium.
Return ONLY JSON: {{"meals": [{{"day": 1, "slot": "lunch", "items": [{{"product_id": "CU001", "quantity": 1}}]}}, ...]}}"""


REPAIR_PROMPT = """The Verifier checked your plan and found these problems:
{problems}
Return a corrected plan for the same request, using only products from the catalog above.
Return ONLY JSON in the same format."""


def _parse_plan(text):
    data = llm.extract_json(text or "")
    try:
        return MealPlan.model_validate(data) if data else None
    except Exception:
        return None


def llm_plan(c: Constraints, retrieval: bool = False, repair_rounds: int = 0):
    """Returns (plan, attempts). `retrieval`: only the safe products; `repair_rounds`: Verifier feedback."""
    t = c.targets
    products = search_for_constraints(CATALOG, c) if retrieval else None
    prompt = LLM_PROMPT.format(catalog=catalog_text(products), budget=c.weekly_budget_krw, meals=c.meals_per_day,
                               slots=", ".join(s.value for s in active_slots(c.meals_per_day)),
                               allergies=", ".join(c.allergies) or "none",
                               equipment=", ".join(e.value for e in c.equipment) or "none",
                               diet=c.diet.value, stores=", ".join(s.value for s in c.stores),
                               repeats=c.max_repeats_per_product, kmin=t.kcal_per_day[0], kmax=t.kcal_per_day[1],
                               prot=t.protein_g_per_day_min, sod=t.sodium_mg_per_day_max)
    messages = [{"role": "user", "content": prompt}]
    plan, attempts = None, 0
    try:
        for attempt in range(repair_rounds + 1):
            attempts = attempt + 1
            answer = chat_retry(messages)
            new = _parse_plan(answer)
            plan = new or plan
            if attempt == repair_rounds:
                break
            if new is None:
                problems = "- your answer was not a valid JSON plan"
            else:
                res = verify(new, CATALOG, c)
                if res.valid:
                    break
                problems = "\n".join(f"- {v.rule}: {v.detail}" for v in res.violations[:25])
            messages += [{"role": "assistant", "content": answer or ""},
                         {"role": "user", "content": REPAIR_PROMPT.format(problems=problems)}]
    except Exception:
        pass
    return plan, attempts


def score(plan, c):
    if plan is None:
        return {"valid": False, "parsed": False, "violations": {"no_plan": 1}, "cost": None, "hard_ok": False}
    res = verify(plan, CATALOG, c)
    rules = Counter(v.rule for v in res.violations)
    hard = {r: n for r, n in rules.items() if r != "nutrition"}
    return {"valid": res.valid, "parsed": True, "violations": dict(rules),
            "cost": res.totals.total_cost_krw if res.totals else None, "hard_ok": not hard}


def summarize(rows, key):
    rs = [r[key] for r in rows if key in r]
    n = len(rs)
    if not n:
        return None
    viol = Counter()
    for r in rs:
        viol.update(r["violations"])
    return {"n": n, "valid_pct": round(100 * sum(r["valid"] for r in rs) / n, 1),
            "hard_constraints_ok_pct": round(100 * sum(r["hard_ok"] for r in rs) / n, 1),
            "parsed_pct": round(100 * sum(r["parsed"] for r in rs) / n, 1),
            "avg_seconds": round(sum(r["seconds"] for r in rs) / n, 1),
            "violations_total": dict(viol)}


PLANNERS = [("llm_only", "LLM-only"), ("llm_retrieval", "LLM + retrieval"),
            ("llm_retrieval_verifier", "LLM + retrieval + Verifier loop (no solver)"), ("dormmeal", "DormMeal")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--time-limit", type=float, default=20)
    ap.add_argument("--skip-llm", action="store_true")
    a = ap.parse_args()
    use_llm = not a.skip_llm and llm.available()
    rows = []
    for i, c in enumerate(scenarios(a.n)):
        row = {"scenario": i + 1, "constraints": json.loads(c.model_dump_json(include={
            "weekly_budget_krw", "meals_per_day", "equipment", "allergies", "diet", "stores"}))}
        t0 = time.time()
        r = optimize(CATALOG, c, time_limit_s=a.time_limit)
        row["dormmeal"] = {**score(r.plan, c), "seconds": round(time.time() - t0, 1), "status": r.status}
        if use_llm:
            for key, retrieval, rounds in (("llm_only", False, 0), ("llm_retrieval", True, 0),
                                           ("llm_retrieval_verifier", True, 2)):
                t0 = time.time()
                plan, attempts = llm_plan(c, retrieval, rounds)
                row[key] = {**score(plan, c), "seconds": round(time.time() - t0, 1), "attempts": attempts}
        rows.append(row)
        print(f"#{i+1:02d} budget={c.weekly_budget_krw} meals={c.meals_per_day} eq={[e.value for e in c.equipment]} "
              f"allerg={c.allergies} diet={c.diet.value} | " +
              " | ".join(f"{key}: valid={row[key]['valid']} hard_ok={row[key]['hard_ok']}"
                         for key, _ in PLANNERS if key in row), flush=True)
    summary = {key: summarize(rows, key) for key, _ in PLANNERS}
    summary.update({"llm_model": llm.MODEL if use_llm else None, "time_limit_s": a.time_limit,
                    "catalog": "catalog.csv", "n": a.n})
    out = Path(__file__).resolve().parent
    (out / "results.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    md = ["# Benchmark results", "",
          f"{a.n} seeded scenarios (seed 42), optimizer time limit {a.time_limit} s, catalog.csv, "
          f"LLM {summary['llm_model']}.",
          "All planners are scored by the same Verifier. *Valid* = no violation at all; "
          "*hard constraints OK* = a plan with no allergen, equipment, diet, store, budget, variety, structure or "
          "unknown-product violation (nutrition gaps allowed).", "",
          "| Planner | Valid | Hard constraints OK | Plan returned | Avg time (s) | Violations (count) |",
          "|---|---|---|---|---|---|"]
    for key, name in PLANNERS:
        s = summary[key]
        if s:
            md.append(f"| {name} | {s['valid_pct']}% | {s['hard_constraints_ok_pct']}% | {s['parsed_pct']}% | "
                      f"{s['avg_seconds']} | {s['violations_total']} |")
        else:
            md.append(f"| {name} | not run (no GEMINI_API_KEY) | | | | |")
    (out / "RESULTS.md").write_text("\n".join(md) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
