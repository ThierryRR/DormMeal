"""Replanning benchmark: 20 weekly events written in free text, on 5 student profiles.

For each event we know the intended meaning (type, product, day, slot, budget, equipment). We measure:
- understood: the parsed event matches the intended one;
- replanned: a new plan is returned and has no hard violation under the intended new constraints;
- respected: the event itself holds in the new plan (sold-out product gone from upcoming meals, skipped
  meal empty, budget kept, missing equipment not needed by any upcoming meal);
- eaten meals kept: meals before the event are unchanged;
- stability: share of upcoming meals that changed.
Two modes: rule-based event parser only, and Gemini first with the rules as fallback (needs GEMINI_API_KEY).

Usage: python benchmark/replan_benchmark.py [--time-limit 15] [--skip-llm]
Writes benchmark/replan_results.json and benchmark/REPLAN.md.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dormmeal import llm  # noqa: E402
from dormmeal.agent import HARD_RULES, DormMealAgent  # noqa: E402
from dormmeal.events import apply_event, parse_event  # noqa: E402
from dormmeal.models import Constraints, Equipment, Event, MealSlot  # noqa: E402
from dormmeal.tools import load_catalog_csv  # noqa: E402
from dormmeal.verifier import verify  # noqa: E402

CATALOG = load_catalog_csv(ROOT / "data" / "catalog.csv")
BY_ID = {p.product_id: p for p in CATALOG}
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
ORDER = {s.value: i for i, s in enumerate(MealSlot)}

PROFILES = [
    ("microwave, 70k", Constraints(weekly_budget_krw=70000, equipment=["microwave"])),
    ("microwave + fridge, 80k", Constraints(weekly_budget_krw=80000, equipment=["microwave", "fridge"])),
    ("kettle + fridge, 60k, fish allergy, 2 meals",
     Constraints(weekly_budget_krw=60000, equipment=["kettle", "fridge"], allergies=["fish"], meals_per_day=2)),
    ("all equipment, 90k, vegetarian",
     Constraints(weekly_budget_krw=90000, equipment=["microwave", "kettle", "fridge"], diet="vegetarian")),
    ("microwave + kettle, 65k, egg allergy",
     Constraints(weekly_budget_krw=65000, equipment=["microwave", "kettle"], allergies=["egg"])),
]
TODAY, NOW = 3, MealSlot.LUNCH     # every event happens on Wednesday before lunch


def short(name: str) -> str:
    return " ".join(name.replace("(", "").replace(")", "").split()[:3]).lower()


def upcoming(plan):
    return [m for m in plan.meals if (m.day, ORDER[m.slot.value]) >= (TODAY, ORDER[NOW.value]) and m.items]


def events_for(i: int, c: Constraints, plan) -> list[tuple[str, Event]]:
    """Four events per profile, one of each type, phrased differently from profile to profile."""
    up = upcoming(plan)
    prods = [it.product_id for m in up for it in m.items if BY_ID[it.product_id].category not in ("drink",)]
    pid = prods[(i * 3) % len(prods)]
    p = BY_ID[pid]
    sold = [f"The {short(p.name_en)} was sold out at {p.store.value}.",
            f"{p.store.value} had no more {short(p.name_en)} today",
            f"I couldn't find the {short(p.name_en)}, it was out of stock",
            f"they ran out of {short(p.name_en)} at my {p.store.value}",
            f"No {short(p.name_en)} left anywhere, sold out"][i]
    slots = [s for s in MealSlot if any(m.slot == s for m in plan.meals)]
    day, slot = [5, 4, 6, 7, 4][i], slots[-1] if i % 2 == 0 else slots[0]
    skip = [f"I'll skip {slot.value} on {DAY_NAMES[day - 1]}",
            f"Eating out with friends on {DAY_NAMES[day - 1]} {'evening' if slot == MealSlot.DINNER else slot.value}",
            f"I won't eat {slot.value} on {DAY_NAMES[day - 1]}, team dinner at a restaurant" if slot == MealSlot.DINNER
            else f"I won't eat {slot.value} on {DAY_NAMES[day - 1]}",
            f"My parents take me to a restaurant on {DAY_NAMES[day - 1]} for {slot.value}",
            f"skip {DAY_NAMES[day - 1][:3]} {slot.value} please"][i]
    new_b = c.weekly_budget_krw - [10000, 15000, 5000, 20000, 10000][i]
    budget = [f"My budget is now {new_b:,} won for the week",
              f"I can only spend {new_b // 1000}k this week",
              f"Money is tight, new budget {new_b:,} KRW",
              f"I lost some money, I only have {new_b:,} won for the whole week now",
              f"weekly budget changed to {new_b} krw"][i]
    have = set(e.value for e in c.equipment)
    lose = "microwave" if "microwave" in have else "kettle"
    equip = [f"The {lose} in my dorm is broken",
             f"Our {lose} stopped working",
             f"My roommate took the {lose} back home, I can't use it anymore",
             f"the {lose} on my floor is not working",
             f"The {lose} was removed from the common room"][i]
    return [(sold, Event(type="sold_out", product_id=pid, store=p.store, raw_text=sold)),
            (skip, Event(type="skip_meal", day=day, slot=slot, raw_text=skip)),
            (budget, Event(type="budget_change", new_budget_krw=new_b, raw_text=budget)),
            (equip, Event(type="equipment_change", equipment=Equipment(lose), available=False, raw_text=equip))]


def understood(parsed: Event | None, truth: Event) -> bool:
    if parsed is None or parsed.type != truth.type:
        return False
    if truth.type == "sold_out":
        return parsed.product_id == truth.product_id
    if truth.type == "skip_meal":
        return parsed.day == truth.day and parsed.slot == truth.slot
    if truth.type == "budget_change":
        return parsed.new_budget_krw == truth.new_budget_krw
    return parsed.equipment == truth.equipment and parsed.available is False


def respected(new_plan, truth: Event, c_true: Constraints) -> bool:
    up = upcoming(new_plan)
    if truth.type == "sold_out":
        return all(it.product_id != truth.product_id for m in up for it in m.items)
    if truth.type == "skip_meal":
        return not any(m.day == truth.day and m.slot == truth.slot and m.items for m in new_plan.meals)
    if truth.type == "budget_change":
        return verify(new_plan, CATALOG, c_true).totals.total_cost_krw <= truth.new_budget_krw
    return all(truth.equipment not in BY_ID[it.product_id].requires for m in up for it in m.items)


def run(use_llm: bool, time_limit: float, base_plans) -> list[dict]:
    agent = DormMealAgent(CATALOG, use_llm=use_llm, time_limit_s=time_limit, relax=False)
    rows = []
    for i, (name, c) in enumerate(PROFILES):
        state = base_plans[i]
        for text, truth in events_for(i, c, state.plan):
            t0 = time.time()
            parsed = parse_event(text, state.plan, CATALOG, today=TODAY, use_llm=use_llm)
            new = agent.replan(state, parsed if parsed is not None else text, today=TODAY, now=NOW)
            secs = round(time.time() - t0, 1)
            c_true, _ = apply_event(c, truth)
            ok_plan = new.plan is not None and new.plan is not state.plan and new.status == "planned"
            hard = [v.rule for v in verify(new.plan, CATALOG, c_true).violations if v.rule in HARD_RULES] if ok_plan else ["no_plan"]
            before = {(m.day, m.slot.value): m.items for m in state.plan.meals
                      if (m.day, ORDER[m.slot.value]) < (TODAY, ORDER[NOW.value])}
            kept = ok_plan and all(m.items == before[(m.day, m.slot.value)] for m in new.plan.meals
                                   if (m.day, m.slot.value) in before)
            up_old = {(m.day, m.slot.value): sorted((x.product_id, x.quantity) for x in m.items) for m in upcoming(state.plan)}
            changed = sum(1 for m in upcoming(new.plan) if up_old.get((m.day, m.slot.value)) !=
                          sorted((x.product_id, x.quantity) for x in m.items)) if ok_plan else None
            row = {"profile": name, "type": truth.type, "text": text, "understood": understood(parsed, truth),
                   "replanned_safe": ok_plan and not hard, "respected": ok_plan and respected(new.plan, truth, c_true),
                   "eaten_kept": kept, "upcoming_changed": changed, "upcoming_total": len(up_old),
                   "hard_violations": hard, "seconds": secs,
                   "parsed": parsed.model_dump(mode="json", exclude={"raw_text"}) if parsed else None}
            rows.append(row)
            print(("LLM " if use_llm else "rules ") + f"{truth.type:16} understood={row['understood']!s:5} "
                  f"safe={row['replanned_safe']!s:5} respected={row['respected']!s:5} | {text}", flush=True)
    return rows


def summarize(rows):
    n = len(rows)
    pct = lambda k: round(100 * sum(1 for r in rows if r[k]) / n, 1)
    ch = [r["upcoming_changed"] / r["upcoming_total"] for r in rows if r["upcoming_changed"] is not None and r["upcoming_total"]]
    by_type = {}
    for t in ("sold_out", "skip_meal", "budget_change", "equipment_change"):
        rs = [r for r in rows if r["type"] == t]
        by_type[t] = f"{sum(r['understood'] for r in rs)}/{len(rs)}"
    return {"n": n, "understood_pct": pct("understood"), "replanned_safe_pct": pct("replanned_safe"),
            "respected_pct": pct("respected"), "eaten_kept_pct": pct("eaten_kept"),
            "avg_upcoming_changed_pct": round(100 * sum(ch) / len(ch), 1) if ch else None,
            "avg_seconds": round(sum(r["seconds"] for r in rows) / n, 1), "understood_by_type": by_type}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--time-limit", type=float, default=15)
    ap.add_argument("--skip-llm", action="store_true")
    a = ap.parse_args()
    planner = DormMealAgent(CATALOG, use_llm=False, time_limit_s=20, relax=False)
    base = [planner.plan(constraints=c) for _, c in PROFILES]
    out = {"rules": run(False, a.time_limit, base)}
    if not a.skip_llm and llm.available():
        out["llm"] = run(True, a.time_limit, base)
    summary = {k: summarize(v) for k, v in out.items()}
    summary["llm_model"] = llm.MODEL if "llm" in out else None
    here = Path(__file__).resolve().parent
    (here / "replan_results.json").write_text(json.dumps({"summary": summary, **out}, indent=2))
    md = ["# Replanning benchmark", "",
          f"20 events (5 profiles x sold out, skipped meal, budget change, equipment lost), all on Wednesday "
          f"before lunch; optimizer {a.time_limit} s. LLM: {summary['llm_model']}.", "",
          "| Event parser | Understood | Replanned, safe | Event respected | Eaten meals kept | Upcoming meals changed | "
          "Avg time | Understood by type (sold out / skip / budget / equipment) |", "|---|---|---|---|---|---|---|---|"]
    for k, name in (("rules", "Rules only"), ("llm", "Gemini + rules fallback")):
        if k in summary:
            s = summary[k]; t = s["understood_by_type"]
            md.append(f"| {name} | {s['understood_pct']}% | {s['replanned_safe_pct']}% | {s['respected_pct']}% | "
                      f"{s['eaten_kept_pct']}% | {s['avg_upcoming_changed_pct']}% | {s['avg_seconds']} s | "
                      f"{t['sold_out']} / {t['skip_meal']} / {t['budget_change']} / {t['equipment_change']} |")
    md += ["", "## Events", "", "| Profile | Type | Message | Rules | Gemini |", "|---|---|---|---|---|"]
    for i, r in enumerate(out["rules"]):
        l = out.get("llm", [None] * len(out["rules"]))[i]
        mark = lambda x: "-" if x is None else ("understood" if x["understood"] else "missed") + \
            (", respected" if x["respected"] else ", not respected")
        md.append(f"| {r['profile']} | {r['type']} | {r['text']} | {mark(r)} | {mark(l)} |")
    (here / "REPLAN.md").write_text("\n".join(md) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
