"""Independent grader using the CSV export, not the application's JSON loader."""

import csv
import math
from pathlib import Path
from statistics import median

DATA = Path(__file__).resolve().parents[1] / "twiggy_genie_v1"


def read(table):
    with (DATA / (table + ".csv")).open(encoding="utf-8-sig", newline="") as source:
        return {row["id"]: row for row in csv.DictReader(source)}


STORES = read("restaurants")
DISHES = read("dishes")
CITIES = sorted({s["city"] for s in STORES.values()})
ETA = {}
for city in CITIES:
    restaurants = [s for s in STORES.values() if s["city"] == city]
    lat, lon = [
        math.radians(median(float(s[key]) for s in restaurants)) for key in ("lat", "lng")
    ]
    for store in restaurants:
        y, x = map(math.radians, map(float, (store["lat"], store["lng"])))
        # Spherical cosine law is independent of the runtime Haversine implementation.
        cosine = math.sin(lat) * math.sin(y) + math.cos(lat) * math.cos(y) * math.cos(x - lon)
        ETA[store["id"]] = math.ceil(6371 * 3 * math.acos(min(1, cosine)))


def eligible(profile, *, quantity=1, budget=None, minutes=None, strict=False, spice=0):
    excluded = set(profile["allergens"])
    cap = profile.get("budget", 500)
    if budget is not None:
        cap = min(cap, budget - int(strict))
    allowed = {
        "veg": ["veg"],
        "eggetarian": ["veg", "egg"],
        "jain": ["veg"],
        "nonveg": ["veg", "egg", "nonveg"],
        "nonveg_only": ["nonveg"],
    }[profile["diet"]]
    for code, dish in DISHES.items():
        store = STORES[dish["restaurant_id"]]
        if store["city"] != profile["city"] or store["is_open"].lower() not in ("true", "1"):
            continue
        if dish["veg_type"] not in allowed or (
            profile["diet"] == "jain" and dish["jain_friendly"].lower() not in ("1", "true")
        ):
            continue
        if excluded.intersection(dish["allergens"].split(";")) or (
            dish["veg_type"] == "egg" and "egg" in excluded
        ):
            continue
        if int(dish["price"]) * quantity > cap or int(dish["spice_level"]) < spice:
            continue
        eta = ETA[store["id"]] + int(dish["prep_minutes"])
        if minutes is None or eta <= minutes:
            yield code, (int(dish["price"]) * 100, eta)


def official_options(case):
    text = case["text"]
    qty = 2 if "for two" in text else (10 if "10 paneer" in text else 1)
    candidates = eligible(
        case["profile"],
        quantity=qty,
        budget=case["expect"].get("max_total"),
        strict="under" in text,
        minutes=30 if "30 minutes" in text else None,
        spice=4 if "spicy" in text else 0,
    )
    for code, values in candidates:
        dish = DISHES[code]
        store = STORES[dish["restaurant_id"]]
        if "dessert" in text and store["cuisine"] != "Desserts":
            continue
        if "chinese" in text and store["cuisine"] != "Chinese":
            continue
        if "Spice House 7" in text and store["name"] != "Spice House 7":
            continue
        if any(
            food in text and food not in dish["name"].lower()
            for food in ("chicken biryani", "paneer biryani", "prawn curry", "egg fried rice")
        ):
            continue
        yield code, values


def inventory(profile, name, qty=1, cap=None, minutes=None, exclude=None):
    """Return eligible dish map matching every token of a dish family name."""
    policy = dict(profile, allergens=sorted(set(profile["allergens"]) | set(exclude or [])))
    return {
        k: v
        for k, v in eligible(
            policy, quantity=qty, budget=cap, strict=cap is not None, minutes=minutes
        )
        if set(name.split()) <= set(DISHES[k]["name"].split())
    }
