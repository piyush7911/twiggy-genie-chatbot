import itertools
import json
from pathlib import Path

from evals.oracle import CITIES, eligible


def test_independent_catalog(client, token):
    results = []
    for city, diet in itertools.product(
        CITIES, ("veg", "nonveg", "eggetarian", "jain", "nonveg_only")
    ):
        profile = {"city": city, "diet": diet, "allergens": [], "budget": 2000}
        headers = token(**profile)
        for allergens, (budget, minutes, qty, strict, spice) in itertools.product(
            ([], ["egg"], ["peanut", "tree_nut"], ["gluten", "dairy", "soy", "shellfish"]),
            [
                (0, 0, 1, False, 0),
                (150, 30, 1, True, 0),
                (300, 30, 1, True, 4),
                (500, 45, 2, False, 0),
                (2000, 90, 1, False, 0),
            ],
        ):
            expected = dict(
                eligible(
                    {**profile, "allergens": allergens},
                    quantity=qty,
                    budget=budget,
                    minutes=minutes,
                    strict=strict,
                    spice=spice,
                )
            )
            args = dict(
                quantity=qty,
                constraints=dict(
                    max_total=budget,
                    max_eta_minutes=minutes,
                    strict_under=strict,
                    min_spice=spice,
                    exclude_allergens=allergens,
                ),
            )
            response = client.post("/api/restaurants/search", headers=headers, json=args)
            assert response.status_code == 200, response.text
            rows = response.json()["restaurants"]
            actual = {
                d["id"]: (d["unit_paise"], d["eta_minutes"])
                for row in rows
                for d in row["dishes"]
            }
            results.append(
                {
                    "city": city,
                    "diet": diet,
                    **args,
                    "expected": len(expected),
                    "actual": len(actual),
                    "equal": expected == actual,
                }
            )
    path = Path(".local/grid.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(results))
    failures = [r for r in results if not r["equal"]]
    assert not failures, failures[:2]
    assert sum(r["actual"] for r in results) > 5000
