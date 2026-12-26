---
name: meal-planning
description: Solve single-restaurant multi-diner meals when distinct people have different diet, spice, or budget rules.
role: catalog_agent
---
- Call `mcp_propose_multi_diner_meal(...)` ONLY for **multiple distinct diner slots** from one restaurant (e.g., *"one Jain dish and one spicy non-veg dish under 800"*). For shared quantities (*"2 chicken biryanis"*, *"dosa for two"*), use `mcp_search_restaurants(..., quantity=N)` instead.
- Propagate global user allergies across every slot; never weaken any diner's diet, allergen, or spice constraint.
- Successful proposals automatically stage a **`Review cart change`** approval card for confirmation.
