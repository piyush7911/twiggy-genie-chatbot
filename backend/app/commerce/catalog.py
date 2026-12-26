from datetime import UTC, datetime, timedelta
from functools import lru_cache
from math import asin, ceil, cos, radians, sin, sqrt

from sqlalchemy import select

from app.db.models import Restaurant

from .contracts import CENTRES, DIETS, Limits, Menu, intersect_diets
from .enrichment import (
    catalog_vocabulary_tokens,
    hybrid_rank_dishes,
    ttl_cache_get,
    ttl_cache_set,
)
from .errors import require
from .rules import scoped_search_violation


def travel_minutes(store, profile):
    lat, lng = (
        CENTRES[profile["city"]]
        if profile.get("lat") is None
        else (profile["lat"], profile["lng"])
    )
    a, b, c, d = map(radians, (lat, lng, store["lat"], store["lng"]))
    h = sin((c - a) / 2) ** 2 + cos(a) * cos(c) * sin((d - b) / 2) ** 2
    return ceil(3 * 2 * 6371 * asin(sqrt(min(h, 1))))


def tighten(saved, extra):
    result = dict(saved)
    if not extra:
        return result
    if extra.diet:
        result["diet"] = intersect_diets(extra.diet, saved.get("diet", "nonveg"))
    result["allergens"] = sorted(set(saved.get("allergens", [])) | set(extra.exclude_allergens))
    if extra.max_total is not None:
        cap = extra.max_total * 100 - int(extra.strict_under)
        result["cap_paise"] = min(
            cap, saved.get("cap_paise", saved.get("budget", extra.max_total) * 100)
        )
        result["budget"] = result["cap_paise"] // 100
    if extra.max_eta_minutes is not None:
        result["eta"] = min(extra.max_eta_minutes, saved.get("eta", extra.max_eta_minutes))
    if extra.deliver_by:
        stamp = extra.deliver_by.timestamp()
        result["deadline"] = min(stamp, saved.get("deadline", stamp))
    return result


def effective(profile, saved):
    profile_budget = int(profile["budget"])
    override_budget = int(saved.get("override_budget") or 0)
    ceiling = max(profile_budget, override_budget)
    return {
        **saved,
        "city": profile["city"],
        "cap_paise": min(
            ceiling * 100,
            saved.get("cap_paise", saved.get("budget", ceiling) * 100),
        ),
        "diet": intersect_diets(profile["diet"], saved.get("diet", "nonveg")),
        "allergens": sorted(set(profile["allergens"]) | set(saved.get("allergens", []))),
        "budget": min(ceiling, saved.get("budget", ceiling)),
        "rules": list(saved.get("rules") or []),
    }


def violation(store, dish, quantity, policy, spice=None, allow_closed=False):
    if store["city"] != policy["city"]:
        return "CITY_MISMATCH"
    if not store["is_open"] and not allow_closed:
        return "RESTAURANT_CLOSED"
    diet = policy["diet"]
    if dish["veg_type"] not in DIETS[diet] or (diet == "jain" and not dish["jain_friendly"]):
        return "DIET_CONFLICT"
    excluded = set(policy["allergens"]) | set(policy.get("guest_exclusions", []))
    if set(dish["allergens"]) & excluded or (dish["veg_type"] == "egg" and "egg" in excluded):
        return "ALLERGEN_CONFLICT"
    if spice and not spice.min_spice <= dish["spice_level"] <= spice.max_spice:
        return "SPICE_CONFLICT"
    if dish["unit_paise"] * quantity > policy["cap_paise"]:
        return "BUDGET_EXCEEDED"
    eta = dish["eta_minutes"]
    if eta > policy.get("eta", eta) or (
        "deadline" in policy
        and (datetime.now(UTC) + timedelta(minutes=eta)).timestamp() > policy["deadline"]
    ):
        return "ETA_EXCEEDED"


@lru_cache(maxsize=1)
def _static_dish_catalog():
    from app.db.seed import read_catalog

    _, dishes = read_catalog()
    by_id = {d["id"]: d for d in dishes}
    by_store: dict[str, list[dict]] = {}
    for d in dishes:
        by_store.setdefault(d["restaurant_id"], []).append(d)
    return by_id, by_store


async def load_catalog(db, profile, ids=None, restaurant_id=None):
    if ids is not None and not ids:
        return {}, {}
    by_id, by_store = _static_dish_catalog()
    stmt = select(Restaurant.data)
    if ids is None:
        stmt = stmt.where(Restaurant.city == profile["city"])
    else:
        store_ids = {by_id[i]["restaurant_id"] for i in ids if i in by_id}
        if not store_ids:
            return {}, {}
        stmt = stmt.where(Restaurant.id.in_(store_ids)).with_for_update(read=True)
    if restaurant_id:
        stmt = stmt.where(Restaurant.id == restaurant_id)
    stores, menu = {}, {}
    for store in await db.scalars(stmt):
        sid = store["id"]
        stores[sid] = store
        travel = travel_minutes(store, profile)
        dish_list = (
            [by_id[i] for i in ids if i in by_id and by_id[i]["restaurant_id"] == sid]
            if ids is not None
            else by_store.get(sid, ())
        )
        for dish in dish_list:
            menu[dish["id"]] = {
                **dish,
                "eta_minutes": dish["prep_minutes"] + travel,
            }
    return stores, menu


def rank(dish, preference):
    primary = {
        "price": dish["unit_paise"],
        "eta": dish["eta_minutes"],
        "rating": -dish["rating"],
    }
    return (
        primary[preference],
        -dish["rating"],
        dish["eta_minutes"],
        dish["unit_paise"],
        dish["id"],
    )


def page(rows, args):
    start = int(args.cursor)
    require(start == 0 or start < len(rows), "INVALID_CURSOR", 422)
    end = start + args.limit
    return rows[start:end], str(end) if end < len(rows) else None


def meal_period():
    hour = (datetime.now(UTC) + timedelta(hours=5, minutes=30)).hour
    return "breakfast" if 5 <= hour < 11 else "lunch" if 11 <= hour < 17 else "dinner"


def meal_style(dish, period):
    keywords = {
        "breakfast": ("dosa", "idli", "poha", "upma", "paratha", "vada", "uttapam"),
        "lunch": ("rice", "thali", "biryani", "dal", "pulao", "khichdi"),
        "dinner": ("curry", "paneer", "naan", "biryani", "tikka", "noodles", "manchurian"),
    }
    return any(word in dish["name"].lower() for word in keywords.get(period, ()))


def _extract_nonveg_prefix(query: str) -> tuple[bool, str]:
    """Strip an explicit 'non-veg only' search prefix without regex."""
    normalized = query.lower().strip()
    for dash in ("‐", "‑", "–", "-", " "):
        normalized = normalized.replace(f"non{dash}veg", "nonveg")
    tokens = normalized.split()
    if not tokens:
        return False, query
    idx = 1 if tokens[0] == "only" and len(tokens) > 1 else 0
    if tokens[idx] not in ("nonveg", "nonvegetarian"):
        return False, query
    idx += 1
    if idx < len(tokens) and tokens[idx] == "only":
        idx += 1
    rest = " ".join(tokens[idx:])
    if rest in {"food", "dishes", "options", "meals"}:
        rest = ""
    return True, rest


def _word_matches(word: str, term: str, prefix_match: bool) -> bool:
    """Match exact token, common singular/plural forms, or Explore prefixes safely."""
    if word == term:
        return True
    if len(term) >= 4 and len(word) >= 4:
        if word == term + "s" or term == word + "s":
            return True
        if (term.endswith("es") and word == term[:-2]) or (
            word.endswith("es") and term == word[:-2]
        ):
            return True
        if (term.endswith("y") and word == term[:-1] + "ies") or (
            word.endswith("y") and term == word[:-1] + "ies"
        ):
            return True
    return prefix_match and len(term) >= 2 and word.startswith(term)


async def discover(db, user, args, compact=False):
    stores, dishes = await load_catalog(
        db, user.profile, restaurant_id=getattr(args, "restaurant_id", None)
    )
    policy = effective(user.profile, tighten(user.cart["limits"], args.constraints))
    menu = isinstance(args, Menu)
    if menu:
        require(args.restaurant_id in stores, "NOT_FOUND", 404)
    else:
        require(not args.city or args.city == policy["city"], "CITY_MISMATCH")
        policy = tighten(
            policy, Limits(diet="veg" if args.veg else None, max_total=args.max_price)
        )
    cache_key = None
    if compact and not menu:
        cache_key = {
            "u": user.id,
            "c": policy["city"],
            "q": args.query,
            "cu": args.cuisine,
            "mo": args.match_on,
            "sb": getattr(args, "sort_by", None),
            "mr": args.min_rating,
            "mp": args.max_price,
            "v": args.veg,
            "qty": args.quantity,
            "ta": getattr(args, "time_aware", False),
            "cur": args.cursor,
            "lim": args.limit,
            "pol": policy,
            "pv": (user.preferences or {}).get("version", 0),
            "cv": (user.cart or {}).get("version", 0),
            "sp": (
                (args.constraints.min_spice, args.constraints.max_spice)
                if args.constraints
                else None
            ),
        }
        if (cached := ttl_cache_get("discover_compact", cache_key)) is not None:
            return cached

    preference = getattr(args, "sort_by", None) or (user.preferences or {}).get(
        "rank_by", "rating"
    )
    prefs = user.preferences or {}
    period = (
        meal_period() if not menu and (args.time_aware or prefs.get("time_aware")) else None
    )
    spice = prefs.get("preferred_spice_max")
    liked_cuisines = {c.casefold() for c in (user.profile.get("liked_cuisines") or []) if c}
    likes = {w.casefold() for w in (user.profile.get("likes") or []) if w}
    dislikes = {w.casefold() for w in (user.profile.get("dislikes") or []) if w}
    if prefs.get("opt_in"):
        liked_cuisines.update(k.casefold() for k in (prefs.get("favorite_cuisines") or {}))
    active_cart_rid = (user.cart or {}).get("restaurant_id")

    query = args.query.lower().strip()
    # Explore also accepts a diet prefix, e.g. "non-veg biryani".
    is_nonveg_prefix, stripped_query = _extract_nonveg_prefix(query)
    if is_nonveg_prefix and (menu or args.match_on == "auto"):
        policy = tighten(policy, Limits(diet="nonveg_only"))
        query = stripped_query
    terms = query.replace("(", " ").replace(")", " ").split()

    def _matches_candidates(candidates, prefix_match):
        return any(
            all(
                any(
                    _word_matches(w, term, prefix_match)
                    for w in value.lower().replace("(", " ").replace(")", " ").split()
                )
                for term in terms
            )
            for value in candidates
        )

    groups = {}
    safe_pool = []
    has_city_literal = False
    prefix_match = not compact and not menu
    for dish in dishes.values():
        rid = dish["restaurant_id"]
        store = stores[rid]
        if menu and rid != args.restaurant_id:
            continue
        if not menu and (
            store["rating"] < args.min_rating
            or args.cuisine.lower() not in store["cuisine"].lower()
        ):
            continue
        # Keep all query terms on one field. A merchant name cannot supply a missing ingredient.
        fields = {
            "dish": (dish["name"], dish["id"]),
            "restaurant": (store["name"], rid),
            "cuisine": (store["cuisine"],),
        }
        field = "dish" if menu else args.match_on
        candidates = fields.get(
            field, (*fields["dish"], *fields["restaurant"], *fields["cuisine"])
        )
        matched_literal = _matches_candidates(candidates, prefix_match)
        if matched_literal and terms:
            has_city_literal = True
        if violation(store, dish, 1 if menu else args.quantity, policy, args.constraints, menu):
            continue
        if (
            not menu
            and policy.get("rules")
            and scoped_search_violation(
                store,
                dish,
                args.quantity,
                policy["rules"],
                stores,
                dishes,
                user.cart.get("lines") or {},
            )
        ):
            continue
        safe_pool.append(dish)
        if not matched_literal:
            continue
        groups.setdefault(rid, []).append(dish)

    # Stage 1 Hybrid Fallback (BM25 + OpenAI Embeddings + Metadata Tags + RRF) for natural/typo queries.
    # Skip partial-word fallback when every query token already belongs to known catalog dish/cuisine words
    # (e.g. "chicken biryani" in a city without biryani should return 0 matches, not "Kung Pao Chicken").
    vocab = catalog_vocabulary_tokens()
    exact_catalog_query = bool(terms) and all(term in vocab for term in terms)
    hybrid_scores: dict[str, float] = {}
    if (
        compact
        and not menu
        and args.match_on == "auto"
        and query
        and not groups
        and not has_city_literal
        and not exact_catalog_query
        and safe_pool
    ):
        hybrid_scores = await hybrid_rank_dishes(query, safe_pool, stores)
        for dish in safe_pool:
            if dish["id"] in hybrid_scores:
                groups.setdefault(dish["restaurant_id"], []).append(dish)

    def sort_key(dish):
        key = rank(dish, preference)
        store_cuisine = stores[dish["restaurant_id"]]["cuisine"].casefold()
        haystack = f"{dish['name']} {store_cuisine}".casefold()
        is_disliked = any(d in haystack for d in dislikes) if dislikes else False
        is_liked = bool(
            (store_cuisine in liked_cuisines) or (likes and any(w in haystack for w in likes))
        )
        hybrid_rank = -round(hybrid_scores.get(dish["id"], 0.0), 4)
        same_cart_store = bool(active_cart_rid and dish["restaurant_id"] != active_cart_rid)
        return (
            is_disliked,
            hybrid_rank if hybrid_scores else 0.0,
            key[0],
            not is_liked,
            spice is not None and dish["spice_level"] > spice,
            not meal_style(dish, period),
            same_cart_store,
            *key[1:],
        )

    for rows in groups.values():
        rows.sort(key=sort_key)
    if menu:
        rows, cursor = page(groups.get(args.restaurant_id, []), args)
        return dict(restaurant=stores[args.restaurant_id], dishes=rows, next_cursor=cursor)

    def restaurant_sort_key(rid):
        best = sort_key(groups[rid][0])
        if preference == "rating":
            return (-stores[rid]["rating"], best)
        return best

    if compact:
        all_candidates = sorted((d for items in groups.values() for d in items), key=sort_key)
        start = int(args.cursor)
        require(start == 0 or start < len(all_candidates), "INVALID_CURSOR", 422)
        count = min(args.limit, 25) if "limit" in args.model_fields_set else 3
        end = start + count
        candidates = all_candidates[start:end]
        next_cursor = str(end) if end < len(all_candidates) else None
        ordered_rids = sorted(groups, key=restaurant_sort_key)
        store_limit = count if start > 0 else min(max(count, 3), 25)
        top_stores = [
            {**stores[rid], "dishes": groups[rid][:3]}
            for rid in ordered_rids[start : start + store_limit]
        ]
        response_payload = dict(
            restaurants=top_stores if (candidates or top_stores) else [],
            recommendations=[
                {**d, "restaurant": stores[d["restaurant_id"]]["name"]} for d in candidates
            ],
            meal_period=period,
            next_cursor=next_cursor,
            empty_reason=None if candidates else "NO_ELIGIBLE_DISH",
        )
        if cache_key is not None:
            ttl_cache_set("discover_compact", cache_key, response_payload)
        return response_payload

    rows, cursor = page(
        [
            {**stores[rid], "dishes": groups[rid]}
            for rid in sorted(groups, key=restaurant_sort_key)
        ],
        args,
    )
    return dict(
        restaurants=rows,
        meal_period=period,
        next_cursor=cursor,
        empty_reason=None if rows else "NO_ELIGIBLE_DISH",
    )
