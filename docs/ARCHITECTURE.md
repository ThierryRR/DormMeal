# Architecture

## Design principle
A predictable workflow with one gate (the Verifier), not a free-form agent loop. The LLM is confined to
turning free text into validated structured data. Everything numeric (cost, promos, nutrition) and every
decision about which products are safe is done by code. This follows the "simplest adequate design" rule:
the task (plan within constraints) is well scoped, so an optimizer is more reliable than an LLM.

## Components
| Module | Responsibility | LLM? |
|---|---|---|
| `parser.py` | Free text -> `Constraints`. Gemini JSON validated by Pydantic; unknown allergens dropped; rule fallback | optional |
| `tools.py` | `search_catalog` (hard filters), `compute_totals` (promos over the week, nutrition of all units) | no |
| `optimizer.py` | CP-SAT model: x[meal, product] units (0-2), y[meal, product] used. Hard: candidates only, budget, 1-3 products and 250-1,000 kcal per meal, at least one main product, at most one plain rice per meal, max 3 meals per product, locked meals. Soft (weighted): daily kcal, protein, sodium, and meals under 10 g of protein. Above 150 candidates, only the best-value products per category are kept. Warm start (greedy), budget lower bound, stability bonus when replanning | no |
| `relaxer.py` | When no plan exists: smallest budget for any plan, budget for a healthy plan, then more repeats / one more equipment / all stores / fewer meals, each checked with a short solve. Never relaxes allergies or diet | no |
| `verifier.py` | Re-checks every plan: unknown product, structure, allergen, equipment, diet, store, preference, variety, budget, nutrition | no |
| `events.py` | Free text -> `Event` (sold_out, skip_meal, budget_change, equipment_change); `apply_event` | optional |
| `agent.py` | parse -> search -> optimize -> verify -> explain; `replan`; shopping list; trace per node | no |
| `db.py` | SQLite tables products, users, plans, preferences, event_logs | no |
| `app.py` | Streamlit UI | no |

## Key decisions and why
1. **CP-SAT instead of an LLM planner.** Hard constraints (allergens, budget) must hold every time; the
   property test checks it on random inputs.
2. **Soft nutrition.** When the budget is too small, the user still gets the closest plan plus a clear list
   of the days that miss a target, instead of "no solution".
3. **Meal realism rules** (main product, kcal per meal) were added after the first plans contained meals
   such as "two plain rice cups". After the student test (plain rice alone, candy with rice), a meal may hold
   at most one plain rice, and meals under 10 g of protein are penalised (soft, so tight budgets still get a plan).
7. **Candidate pruning**: with the 390-product catalog the model was too large to converge in 20 s (often no
   plan at all). Keeping the best energy-per-won and protein-per-won products of each category fixed it.
8. **Relaxer** (requirement F9): an impossible request gets ranked, concrete changes instead of a dead end.
4. **Explicit state machine instead of LangGraph** (planned in week 1): same nodes, no extra dependency,
   easier to test.
5. **Stability bonus when replanning**: a sold-out item should not reshuffle the whole week.
6. **Time limit (20 s)**: the plan is the best found, not always the proven optimum (see `docs/EVALUATION.md`).

## Data flow for replanning
`replan(state, text, today, next_meal)`: parse the event -> update constraints (e.g. add to
`unavailable_product_ids`) -> lock meals before (today, next_meal) -> optimize the rest with the old plan as
hint and stability bonus -> verify -> message "N meals kept, M upcoming meals changed".

## Security and privacy
- API key read from the environment or Streamlit secrets; never in code, logs or notebook outputs.
- LLM output is data: validated against a schema, unknown values dropped, rule fallback on failure.
- Stored data: nickname, constraints (including allergies), plans, likes. No real name, no location.
