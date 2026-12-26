"""Scoped per-dish, per-cuisine, per-diet, and per-spice session budget/ETA rules."""

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator

ScopeType = Literal["dish", "cuisine", "veg_type", "spice"]

CUISINE_ALIASES = {
    "sweet": "Desserts",
    "sweets": "Desserts",
    "dessert": "Desserts",
    "desserts": "Desserts",
    "meetha": "Desserts",
    "mithai": "Desserts",
    "biryani": "Biryani",
    "chinese": "Chinese",
    "healthy": "Healthy",
    "north indian": "North Indian",
    "seafood": "Seafood",
    "south indian": "South Indian",
    "street food": "Street Food",
    "chaat": "Street Food",
}

DIET_TARGET_ALIASES = {
    "veg": "veg",
    "vegetarian": "veg",
    "shakahari": "veg",
    "jain": "jain",
    "egg": "egg",
    "eggetarian": "eggetarian",
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non veg": "nonveg",
    "non-vegetarian": "nonveg",
    "nonveg_only": "nonveg",
}


class ScopedRule(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:8], min_length=1, max_length=32)
    scope_type: ScopeType
    targets: list[str] = Field(min_length=1, max_length=8)
    max_total: int | None = Field(None, ge=1, le=100000)
    max_eta_minutes: int | None = Field(None, ge=1, le=180)
    label: str | None = Field(None, max_length=80)

    @model_validator(mode="after")
    def validate_rule(self):
        cleaned: list[str] = []
        for raw in self.targets:
            text = " ".join(str(raw).split())
            if not text:
                continue
            low = text.casefold()
            if self.scope_type == "cuisine":
                text = CUISINE_ALIASES.get(low, text)
            elif self.scope_type == "veg_type":
                text = DIET_TARGET_ALIASES.get(low, low)
            elif self.scope_type == "spice":
                text = (
                    "spicy"
                    if low in ("spicy", "hot", "teekha", "tikha")
                    else "mild"
                    if low in ("mild", "not spicy", "kam teekha")
                    else low
                )
            if text not in cleaned:
                cleaned.append(text)
        if not cleaned:
            raise ValueError("Scoped rule needs at least one target")
        if self.max_total is None and self.max_eta_minutes is None:
            raise ValueError("Scoped rule must specify max_total or max_eta_minutes")
        self.targets = cleaned
        if not self.label:
            head = ", ".join(t.title() if self.scope_type == "dish" else t for t in cleaned)
            if self.scope_type == "veg_type":
                names = {
                    "veg": "Veg",
                    "jain": "Jain",
                    "nonveg": "Non-veg",
                    "egg": "Egg",
                    "eggetarian": "Veg + egg",
                }
                head = ", ".join(names.get(t, t.title()) for t in cleaned)
            elif self.scope_type == "spice":
                head = ", ".join(t.title() for t in cleaned)
            caps = []
            if self.max_total is not None:
                caps.append(f"≤ ₹{self.max_total}")
            if self.max_eta_minutes is not None:
                caps.append(f"≤ {self.max_eta_minutes}m")
            self.label = f"{head} · {' '.join(caps)}"
        return self


def normalize_rules(raw_rules: list[dict] | None) -> list[dict]:
    """Validate and serialize scoped rules deterministically."""
    if not raw_rules:
        return []
    return [ScopedRule.model_validate(item).model_dump(mode="json") for item in raw_rules[:12]]


def _token_match(word: str, term: str) -> bool:
    if word == term:
        return True
    if len(term) >= 4 and len(word) >= 4:
        return word == term + "s" or term == word + "s"
    return False


def dish_matches_rule(store: dict, dish: dict, rule: dict) -> bool:
    """Return True if a dish/store falls under a scoped budget/ETA rule."""
    scope_type = rule["scope_type"]
    targets = rule["targets"]
    if scope_type == "cuisine":
        cuisine_low = store["cuisine"].casefold()
        return any(t.casefold() in cuisine_low for t in targets)
    if scope_type == "veg_type":
        vtype = dish["veg_type"]
        for target in targets:
            if target == "veg" and vtype == "veg":
                return True
            if target == "jain" and vtype == "veg" and dish.get("jain_friendly"):
                return True
            if target == "egg" and vtype == "egg":
                return True
            if target == "eggetarian" and vtype in ("veg", "egg"):
                return True
            if target == "nonveg" and vtype == "nonveg":
                return True
        return False
    if scope_type == "spice":
        spice = dish.get("spice_level", 0)
        for target in targets:
            if target == "spicy" and spice >= 4:
                return True
            if target == "mild" and spice <= 2:
                return True
            if target.isdigit() and spice >= int(target):
                return True
        return False
    if scope_type == "dish":
        dish_words = dish["name"].casefold().replace("(", " ").replace(")", " ").split()
        for target in targets:
            if target == dish["id"]:
                return True
            t_words = target.casefold().replace("(", " ").replace(")", " ").split()
            if t_words and all(any(_token_match(w, tw) for w in dish_words) for tw in t_words):
                return True
        return False
    return False


def scoped_cart_violations(
    stores: dict, dishes: dict, lines: dict[str, int], rules: list[dict]
) -> list[str]:
    """Check combined category totals and delivery ETAs against all active scoped rules."""
    if not rules or not lines:
        return []
    reasons: set[str] = set()
    for rule in rules:
        matched_total = 0
        matched_eta = 0
        matched_any = False
        for did, qty in lines.items():
            dish = dishes.get(did)
            if not dish:
                continue
            store = stores.get(dish["restaurant_id"])
            if not store or not dish_matches_rule(store, dish, rule):
                continue
            matched_any = True
            matched_total += qty * dish["unit_paise"]
            matched_eta = max(matched_eta, dish["eta_minutes"])
        if not matched_any:
            continue
        if rule.get("max_total") is not None and matched_total > rule["max_total"] * 100:
            reasons.add("SCOPED_BUDGET_EXCEEDED")
        if rule.get("max_eta_minutes") is not None and matched_eta > rule["max_eta_minutes"]:
            reasons.add("SCOPED_ETA_EXCEEDED")
    return sorted(reasons)


def scoped_search_violation(
    store: dict,
    dish: dict,
    quantity: int,
    rules: list[dict],
    existing_stores: dict,
    existing_dishes: dict,
    existing_lines: dict[str, int],
) -> str | None:
    """Enforce active scoped rules + remaining cart headroom when discovering dishes."""
    if not rules:
        return None
    for rule in rules:
        if not dish_matches_rule(store, dish, rule):
            continue
        if rule.get("max_total") is not None:
            used_paise = 0
            for did, qty in (existing_lines or {}).items():
                ed = existing_dishes.get(did)
                if not ed:
                    continue
                es = existing_stores.get(ed["restaurant_id"])
                if es and dish_matches_rule(es, ed, rule):
                    used_paise += qty * ed["unit_paise"]
            if used_paise + quantity * dish["unit_paise"] > rule["max_total"] * 100:
                return "BUDGET_EXCEEDED"
        if (
            rule.get("max_eta_minutes") is not None
            and dish["eta_minutes"] > rule["max_eta_minutes"]
        ):
            return "ETA_EXCEEDED"
    return None
