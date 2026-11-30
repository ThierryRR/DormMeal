# Benchmark results

30 seeded scenarios (seed 42), optimizer time limit 20.0 s, catalog.csv, LLM gemini-3.1-flash-lite.
All planners are scored by the same Verifier. *Valid* = no violation at all; *hard constraints OK* = a plan with no allergen, equipment, diet, store, budget, variety, structure or unknown-product violation (nutrition gaps allowed).

| Planner | Valid | Hard constraints OK | Plan returned | Avg time (s) | Violations (count) |
|---|---|---|---|---|---|
| LLM-only | 0.0% | 0.0% | 100.0% | 5.1 | {'equipment': 104, 'allergen': 8, 'budget': 24, 'nutrition': 334, 'store': 10, 'variety': 32} |
| LLM + retrieval | 0.0% | 0.0% | 100.0% | 5.4 | {'unknown_product': 10, 'budget': 25, 'nutrition': 263, 'equipment': 3, 'variety': 21, 'allergen': 3} |
| LLM + retrieval + Verifier loop (no solver) | 0.0% | 3.3% | 100.0% | 11.9 | {'nutrition': 293, 'variety': 22, 'budget': 26, 'unknown_product': 2} |
| DormMeal | 33.3% | 86.7% | 86.7% | 18.4 | {'nutrition': 182, 'no_plan': 4} |
