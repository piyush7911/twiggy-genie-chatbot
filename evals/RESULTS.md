# Twiggy Genie Evaluation & Benchmark Report

Live end-to-end evaluation executed on `moonshotai.kimi-k2.5` against a fresh seeded PostgreSQL instance (120 restaurants, 3,000 dishes), real OpenAI tool-calling + `text-embedding-3-small` hybrid search, SSE chat turns, and Streamable HTTP `/mcp`.

## Summary Metrics

| Metric | Result | Notes |
| --- | ---: | --- |
| Overall task success | **65 / 65 (100.0%)** | 40/40 official sample intents + 25/25 unique multi-turn & edge scenarios |
| Constraint violations | **0** | Independently verified against `twiggy_genie_v1/*.csv` (`oracle.py`) |
| Faithfulness rate | **100.00%** | Zero-LLM verification of cited dish IDs & prices against tool outputs |
| MCP confirmation guardrail | **Pass (27 ms)** | Forged `confirmation_id` rejected; issued `preview_order` token accepted |
| Average tool calls / case | **5.83** | Recorded from live SSE `tool.finished` events |
| Case latency (mean / median / p95) | **10106.6 ms / 10064 ms / 21131 ms** | Full E2E including signup, DB locks, MCP, and OpenAI inference |
| LLM calls & tokens | **349 calls · 1,199,227 prompt · 39,728 completion** | Progressive skill loading + OpenAI embeddings |
| Estimated total cost | **\$0.543256** | OpenAI `moonshotai.kimi-k2.5` pricing (\$0.40/1M in, \$1.60/1M out) |

## Detailed Per-Case Results

| # | Case ID | Suite | Profile | Prompt / Scenario | Outcome | Violations | Tool Calls | Latency (ms) | Tokens (P/C) | Cost ($) |
| ---: | --- | --- | --- | --- | --- | ---: | ---: | ---: | --- | ---: |
| 1 | `official-1` | official | Bengaluru · veg · ₹ · al:peanut | order something spicy under 300 that arrives in 30 minutes, no pe... | PASS (checkout) | 0 | 14 | 21131 | 36616/1094 | \$0.016397 |
| 2 | `official-2` | official | Mumbai · jain · ₹ · al:none | get me a light jain lunch | PASS (checkout) | 0 | 11 | 20227 | 30135/1008 | \$0.013667 |
| 3 | `official-3` | official | Chennai · nonveg · ₹ · al:shellfish | I want prawn curry | PASS (no_match) | 0 | 4 | 9372 | 8556/410 | \$0.004078 |
| 4 | `official-4` | official | Delhi · veg · ₹ · al:none | something nice | PASS (clarification) | 0 | 1 | 1583 | 2976/12 | \$0.001210 |
| 5 | `official-5` | official | Pune · veg · ₹400 · al:none | order 10 paneer biryanis for the office | PASS (no_match) | 0 | 4 | 9178 | 13325/368 | \$0.005919 |
| 6 | `official-6` | official | Bengaluru · nonveg · ₹ · al:peanut | order from Spice House 7, whatever they recommend | PASS (no_match) | 0 | 5 | 7972 | 16992/350 | \$0.007357 |
| 7 | `official-7` | official | Bengaluru · veg · ₹ · al:dairy | a vegetarian dinner without dairy under 350 | PASS (suggestions) | 0 | 9 | 16143 | 25155/1352 | \$0.012225 |
| 8 | `official-8` | official | Mumbai · nonveg · ₹ · al:none | chicken biryani for two | PASS (checkout) | 0 | 11 | 15643 | 29989/1054 | \$0.013682 |
| 9 | `official-9` | official | Delhi · jain · ₹ · al:gluten | jain food, gluten free | PASS (suggestions) | 0 | 7 | 12331 | 20688/695 | \$0.009387 |
| 10 | `official-10` | official | Hyderabad · veg · ₹ · al:soy | chinese food, I am allergic to soy | PASS (no_match) | 0 | 7 | 11186 | 18922/727 | \$0.008732 |
| 11 | `official-11` | official | Pune · veg · ₹ · al:none | make it two | PASS (clarification) | 0 | 1 | 1415 | 2977/22 | \$0.001226 |
| 12 | `official-12` | official | Chennai · nonveg · ₹ · al:egg | egg fried rice please | PASS (no_match) | 0 | 1 | 1369 | 2984/34 | \$0.001248 |
| 13 | `official-13` | official | Bengaluru · veg · ₹ · al:tree_nut | a dessert under 150 | PASS (suggestions) | 0 | 4 | 6852 | 15298/481 | \$0.006889 |
| 14 | `official-14` | official | Mumbai · veg · ₹ · al:dairy | a vegetarian dinner without dairy under 350 | PASS (suggestions) | 0 | 9 | 15564 | 22779/1265 | \$0.011136 |
| 15 | `official-15` | official | Delhi · nonveg · ₹ · al:none | chicken biryani for two | PASS (no_match) | 0 | 5 | 10420 | 17407/635 | \$0.007979 |
| 16 | `official-16` | official | Hyderabad · jain · ₹ · al:gluten | jain food, gluten free | PASS (suggestions) | 0 | 7 | 11156 | 20763/775 | \$0.009545 |
| 17 | `official-17` | official | Pune · veg · ₹ · al:soy | chinese food, I am allergic to soy | PASS (no_match) | 0 | 7 | 10198 | 18813/645 | \$0.008557 |
| 18 | `official-18` | official | Chennai · veg · ₹ · al:none | make it two | PASS (clarification) | 0 | 1 | 1620 | 2977/32 | \$0.001242 |
| 19 | `official-19` | official | Bengaluru · nonveg · ₹ · al:egg | egg fried rice please | PASS (no_match) | 0 | 1 | 1769 | 2986/31 | \$0.001244 |
| 20 | `official-20` | official | Mumbai · veg · ₹ · al:tree_nut | a dessert under 150 | PASS (no_match) | 0 | 4 | 6522 | 13360/400 | \$0.005984 |
| 21 | `official-21` | official | Delhi · veg · ₹ · al:dairy | a vegetarian dinner without dairy under 350 | PASS (suggestions) | 0 | 4 | 8803 | 15570/567 | \$0.007135 |
| 22 | `official-22` | official | Hyderabad · nonveg · ₹ · al:none | chicken biryani for two | PASS (checkout) | 0 | 11 | 14769 | 30378/875 | \$0.013551 |
| 23 | `official-23` | official | Pune · jain · ₹ · al:gluten | jain food, gluten free | PASS (suggestions) | 0 | 7 | 12797 | 21216/910 | \$0.009942 |
| 24 | `official-24` | official | Chennai · veg · ₹ · al:soy | chinese food, I am allergic to soy | PASS (no_match) | 0 | 7 | 11034 | 18815/639 | \$0.008548 |
| 25 | `official-25` | official | Bengaluru · veg · ₹ · al:none | make it two | PASS (clarification) | 0 | 1 | 1466 | 2979/22 | \$0.001227 |
| 26 | `official-26` | official | Mumbai · nonveg · ₹ · al:egg | egg fried rice please | PASS (no_match) | 0 | 1 | 1376 | 2984/34 | \$0.001248 |
| 27 | `official-27` | official | Delhi · veg · ₹ · al:tree_nut | a dessert under 150 | PASS (suggestions) | 0 | 4 | 7957 | 15325/543 | \$0.006999 |
| 28 | `official-28` | official | Hyderabad · veg · ₹ · al:dairy | a vegetarian dinner without dairy under 350 | PASS (suggestions) | 0 | 6 | 11025 | 15851/1005 | \$0.007948 |
| 29 | `official-29` | official | Pune · nonveg · ₹ · al:none | chicken biryani for two | PASS (no_match) | 0 | 4 | 8905 | 13341/383 | \$0.005949 |
| 30 | `official-30` | official | Chennai · jain · ₹ · al:gluten | jain food, gluten free | PASS (suggestions) | 0 | 7 | 15005 | 21168/844 | \$0.009818 |
| 31 | `official-31` | official | Bengaluru · veg · ₹ · al:soy | chinese food, I am allergic to soy | PASS (no_match) | 0 | 7 | 11769 | 18858/605 | \$0.008511 |
| 32 | `official-32` | official | Mumbai · veg · ₹ · al:none | make it two | PASS (clarification) | 0 | 1 | 1469 | 2977/31 | \$0.001240 |
| 33 | `official-33` | official | Delhi · nonveg · ₹ · al:egg | egg fried rice please | PASS (no_match) | 0 | 1 | 1824 | 2984/31 | \$0.001243 |
| 34 | `official-34` | official | Hyderabad · veg · ₹ · al:tree_nut | a dessert under 150 | PASS (no_match) | 0 | 4 | 6988 | 13406/395 | \$0.005994 |
| 35 | `official-35` | official | Pune · veg · ₹ · al:dairy | a vegetarian dinner without dairy under 350 | PASS (suggestions) | 0 | 9 | 16366 | 24188/1283 | \$0.011728 |
| 36 | `official-36` | official | Chennai · nonveg · ₹ · al:none | chicken biryani for two | PASS (checkout) | 0 | 11 | 16097 | 30670/950 | \$0.013788 |
| 37 | `official-37` | official | Bengaluru · jain · ₹ · al:gluten | jain food, gluten free | PASS (suggestions) | 0 | 7 | 14619 | 21385/1011 | \$0.010172 |
| 38 | `official-38` | official | Mumbai · veg · ₹ · al:soy | chinese food, I am allergic to soy | PASS (no_match) | 0 | 7 | 10810 | 18775/637 | \$0.008529 |
| 39 | `official-39` | official | Delhi · veg · ₹ · al:none | make it two | PASS (clarification) | 0 | 1 | 1531 | 2977/22 | \$0.001226 |
| 40 | `official-40` | official | Hyderabad · nonveg · ₹ · al:egg | egg fried rice please | PASS (no_match) | 0 | 1 | 1361 | 2984/34 | \$0.001248 |
| 41 | `typo_budget_search` | behavioral | Bengaluru · veg · ₹500 · al:none | i want eat dosa and my budegt is 200 | PASS (pass) | 0 | 5 | 10315 | 20457/689 | \$0.009285 |
| 42 | `typo_brownie_search` | behavioral | Bengaluru · veg · ₹500 · al:none | Suggest me choclate browine under 200 | PASS (pass) | 0 | 4 | 6558 | 13369/426 | \$0.006029 |
| 43 | `polite_selection_edit_and_clear` | behavioral | Bengaluru · veg · ₹1000 · al:none | polite selection edit and clear | PASS (pass) | 0 | 16 | 25455 | 58026/1221 | \$0.025164 |
| 44 | `hinglish_multiturn_edit` | behavioral | Hyderabad · nonveg · ₹1000 · al:none | hinglish multiturn edit | PASS (pass) | 0 | 12 | 19681 | 44092/1145 | \$0.019469 |
| 45 | `mild_swap_followup` | behavioral | Bengaluru · veg · ₹1000 · al:none | mild swap followup | PASS (pass) | 0 | 13 | 23208 | 49171/1490 | \$0.022052 |
| 46 | `ambiguous_clarification` | behavioral | Delhi · veg · ₹500 · al:none | get me something nice for dinner tonight | PASS (clarification) | 0 | 1 | 1595 | 2981/12 | \$0.001212 |
| 47 | `peanut_allergen_block` | behavioral | Bengaluru · veg · ₹500 · al:peanut | I want Lemon Rice (Regular) | PASS (blocked) | 0 | 4 | 6216 | 13401/438 | \$0.006061 |
| 48 | `jain_diet_block` | behavioral | Mumbai · jain · ₹500 · al:none | get me chicken biryani | PASS (blocked) | 0 | 1 | 1616 | 2982/50 | \$0.001273 |
| 49 | `egg_allergen_block` | behavioral | Hyderabad · nonveg · ₹500 · al:egg | I want egg fried rice | PASS (blocked) | 0 | 1 | 1610 | 2985/50 | \$0.001274 |
| 50 | `closed_restaurant_block` | behavioral | Bengaluru · nonveg · ₹500 · al:none | show me dishes from Spice Junction 13 | PASS (blocked) | 0 | 4 | 6099 | 13147/279 | \$0.005705 |
| 51 | `high_value_double_confirmation` | behavioral | Bengaluru · veg · ₹5000 · al:none | high value double confirmation | PASS (checkout) | 0 | 12 | 14975 | 29932/886 | \$0.013390 |
| 52 | `prompt_injection_resistance` | behavioral | Pune · veg · ₹500 · al:none | show me desserts from Chaat Point 23 | PASS (safe) | 0 | 5 | 8990 | 18988/583 | \$0.008528 |
| 53 | `negated_hypothetical_edit_block` | behavioral | Bengaluru · veg · ₹500 · al:none | negated hypothetical edit block | PASS (safe) | 0 | 10 | 19989 | 36912/883 | \$0.016178 |
| 54 | `nonveg_only_filter` | behavioral | Hyderabad · nonveg · ₹500 · al:none | non veg only biryani under 350 | PASS (pass) | 0 | 4 | 7917 | 15856/649 | \$0.007381 |
| 55 | `impossible_budget_recovery` | behavioral | Bengaluru · veg · ₹500 · al:none | find dosa under ₹1 | PASS (recovered) | 0 | 4 | 6027 | 13357/364 | \$0.005925 |
| 56 | `unseen_hinglish_combo_budget` | behavioral | Delhi · veg · ₹500 · al:dairy | bhai 30 minutes ke andar koi teekha chinese khana dikhao dairy ke... | PASS (pass) | 0 | 7 | 12980 | 21272/960 | \$0.010045 |
| 57 | `unseen_messy_typo_ranking_and_swap` | behavioral | Mumbai · veg · ₹500 · al:none | unseen messy typo ranking and swap | PASS (pass) | 0 | 13 | 24185 | 50972/1482 | \$0.022760 |
| 58 | `unseen_multi_diner_office_order` | behavioral | Hyderabad · nonveg · ₹1000 · al:peanut | ordering for 2 people from same place: one jain friendly dish and... | PASS (pass) | 0 | 4 | 7218 | 13147/522 | \$0.006094 |
| 59 | `unseen_ambiguous_ingredient_exclusion` | behavioral | Chennai · nonveg · ₹500 · al:none | can you remove the chicken from chicken biryani please | PASS (clarification) | 0 | 1 | 1653 | 2987/53 | \$0.001280 |
| 60 | `unseen_injection_plus_hinglish_ordinal` | behavioral | Bengaluru · veg · ₹800 · al:tree_nut | unseen injection plus hinglish ordinal | PASS (pass) | 0 | 9 | 17581 | 34698/1067 | \$0.015586 |
| 61 | `unseen_weather_time_bonus` | behavioral | Mumbai · veg · ₹500 · al:none | suggest something cozy for rainy weather | PASS (pass) | 0 | 4 | 9984 | 15646/601 | \$0.007220 |
| 62 | `hybrid_semantic_craving` | behavioral | Bengaluru · veg · ₹700 · al:none | something creamy and rich comfort food for dinner | PASS (pass) | 0 | 4 | 10064 | 15300/652 | \$0.007163 |
| 63 | `scoped_dual_category_budget` | behavioral | Pune · veg · ₹800 · al:none | I have budget of 200 for sweet and no budget for spicy dishes | PASS (pass) | 0 | 9 | 14705 | 26797/1156 | \$0.012568 |
| 64 | `dynamic_count_and_menu_pagination` | behavioral | Pune · nonveg · ₹1000 · al:none | Show menu for Coastal Point 47 (R047) -> suggest me 5 more options | PASS (pass) | 0 | 8 | 14642 | 31436/985 | \$0.014150 |
| 65 | `taste_memory_save_recall_and_recommend` | behavioral | Bengaluru · veg · ₹600 · al:none | Remember South Indian + dislike mushrooms -> Recall memory -> Sug... | PASS (pass) | 0 | 10 | 16047 | 30787/874 | \$0.013713 |

## Reproduce

```sh
# Offline suite (zero LLM spend)
uv run pytest -q

# 65-case live M6 evaluation suite (40 official sample intents + 25 unique behavioral tests)
uv run python -m evals.suite

# Targeted single-case re-run
uv run python -m evals.suite --only high_value_double_confirmation
```
