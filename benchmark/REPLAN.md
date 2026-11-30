# Replanning benchmark

20 events (5 profiles x sold out, skipped meal, budget change, equipment lost), all on Wednesday before lunch; optimizer 10.0 s. LLM: gemini-3.1-flash-lite.

| Event parser | Understood | Replanned, safe | Event respected | Eaten meals kept | Upcoming meals changed | Avg time | Understood by type (sold out / skip / budget / equipment) |
|---|---|---|---|---|---|---|---|
| Rules only | 85.0% | 90.0% | 85.0% | 90.0% | 61.6% | 7.2 s | 3/5 / 5/5 / 5/5 / 4/5 |
| Gemini + rules fallback | 95.0% | 100.0% | 95.0% | 100.0% | 57.9% | 17.9 s | 4/5 / 5/5 / 5/5 / 5/5 |

## Events

| Profile | Type | Message | Rules | Gemini |
|---|---|---|---|---|
| microwave, 70k | sold_out | The instant white rice was sold out at Emart24. | understood, respected | understood, respected |
| microwave, 70k | skip_meal | I'll skip dinner on Friday | understood, respected | understood, respected |
| microwave, 70k | budget_change | My budget is now 60,000 won for the week | understood, respected | understood, respected |
| microwave, 70k | equipment_change | The microwave in my dorm is broken | understood, respected | understood, respected |
| microwave + fridge, 80k | sold_out | CU had no more brown rice instant today | understood, respected | understood, respected |
| microwave + fridge, 80k | skip_meal | Eating out with friends on Thursday breakfast | understood, respected | understood, respected |
| microwave + fridge, 80k | budget_change | I can only spend 65k this week | understood, respected | understood, respected |
| microwave + fridge, 80k | equipment_change | Our microwave stopped working | missed, not respected | understood, respected |
| kettle + fridge, 60k, fish allergy, 2 meals | sold_out | I couldn't find the seoul milk whole, it was out of stock | missed, not respected | missed, not respected |
| kettle + fridge, 60k, fish allergy, 2 meals | skip_meal | I won't eat dinner on Saturday, team dinner at a restaurant | understood, respected | understood, respected |
| kettle + fridge, 60k, fish allergy, 2 meals | budget_change | Money is tight, new budget 55,000 KRW | understood, respected | understood, respected |
| kettle + fridge, 60k, fish allergy, 2 meals | equipment_change | My roommate took the kettle back home, I can't use it anymore | understood, respected | understood, respected |
| all equipment, 90k, vegetarian | sold_out | they ran out of seoul milk whole at my 7-Eleven | missed, not respected | understood, respected |
| all equipment, 90k, vegetarian | skip_meal | My parents take me to a restaurant on Sunday for breakfast | understood, respected | understood, respected |
| all equipment, 90k, vegetarian | budget_change | I lost some money, I only have 70,000 won for the whole week now | understood, respected | understood, respected |
| all equipment, 90k, vegetarian | equipment_change | the microwave on my floor is not working | understood, respected | understood, respected |
| microwave + kettle, 65k, egg allergy | sold_out | No spicy chicken stir-fried left anywhere, sold out | understood, respected | understood, respected |
| microwave + kettle, 65k, egg allergy | skip_meal | skip Thu dinner please | understood, respected | understood, respected |
| microwave + kettle, 65k, egg allergy | budget_change | weekly budget changed to 55000 krw | understood, respected | understood, respected |
| microwave + kettle, 65k, egg allergy | equipment_change | The microwave was removed from the common room | understood, respected | understood, respected |
