"""Bounded single-restaurant allocation and reviewed cart proposals."""

import asyncio
import time
from datetime import UTC, datetime, timedelta

from app.db.models import Draft, Proposal, identifier

from .cart import inspect_cart
from .catalog import effective, load_catalog, tighten, violation
from .contracts import Limits
from .enrichment import dish_family as family
from .errors import require


def solve(stores, dishes, spec, policy, args):
    deadline = time.thread_time() + 0.25
    visited = 0
    best = []
    by_store = {}
    for dish in dishes.values():
        by_store.setdefault(dish["restaurant_id"], []).append(dish)
    for rid, menu in by_store.items():
        store = stores[rid]
        if spec.restaurant_id and rid != spec.restaurant_id:
            continue
        if (
            args.cuisine.lower() not in store["cuisine"].lower()
            or store["rating"] < args.min_rating
        ):
            continue
        choices = []
        for slot in spec.slots:
            local = tighten(policy, Limits(diet=slot.diet, max_total=slot.max_total))
            choices.append(
                sorted(
                    [
                        d
                        for d in menu
                        if (not slot.dish_id or slot.dish_id == d["id"])
                        and (not slot.require_type or slot.require_type == d["veg_type"])
                        and slot.family.casefold() in family(d["name"])
                        and not violation(store, d, slot.quantity, local, args.constraints)
                    ],
                    key=lambda d: (d["unit_paise"], d["eta_minutes"], -d["rating"], d["id"]),
                )
            )
        if not all(choices):
            continue
        order = sorted(range(len(choices)), key=lambda i: len(choices[i]))
        floor = [0] * (len(order) + 1)
        for j in reversed(range(len(order))):
            i = order[j]
            floor[j] = floor[j + 1] + choices[i][0]["unit_paise"] * spec.slots[i].quantity
        selected = [None] * len(order)

        def visit(depth, cost, eta, rating, used, lines):
            nonlocal visited
            visited += 1
            if visited > 100000 or time.thread_time() > deadline:
                raise TimeoutError
            minimum = cost + floor[depth]
            if minimum > policy["budget"] * 100:
                return
            key = (minimum, eta) if spec.objective == "cheapest" else (eta, minimum)
            if len(best) == 3 and key > best[-1][0][:2]:
                return
            if depth == len(order):
                rank = (*key, -rating, tuple(selected))
                best.append((rank, lines, selected.copy()))
                best.sort(key=lambda row: row[0])
                del best[3:]
                return
            index = order[depth]
            qty = spec.slots[index].quantity
            for dish in choices[index]:
                name = family(dish["name"])
                if spec.distinct and name in used:
                    continue
                code = dish["id"]
                count = lines.get(code, 0) + qty
                if count > 50:
                    continue
                selected[index] = code
                visit(
                    depth + 1,
                    cost + dish["unit_paise"] * qty,
                    max(eta, dish["eta_minutes"]),
                    rating + dish["rating"],
                    used | {name},
                    {**lines, code: count},
                )

        try:
            visit(0, 0, 0, 0, set(), {})
        except TimeoutError:
            return best, False
    return best, True


async def propose(db, user, lines, limits, allocations, source=None):
    candidate = {**user.cart, "lines": lines, "allocations": allocations, "limits": limits}
    result = await inspect_cart(db, user, candidate)
    if result["blocking_reasons"]:
        require(False, result["blocking_reasons"][0])
    view = result["cart"]
    original = (await inspect_cart(db, user, user.cart))["cart"]
    proposal = Proposal(
        id=identifier(),
        owner=user.id,
        version=user.cart["version"],
        expires=datetime.now(UTC) + timedelta(minutes=5),
        snapshot={
            "cart": view,
            "allocations": allocations,
            "lines": lines,
            "limits": limits,
            "source": source,
        },
    )
    db.add(proposal)
    return dict(
        proposal_id=proposal.id,
        expires_at=proposal.expires,
        previous_total_paise=original["total_paise"],
        cart=view,
        requires_switch=bool(
            original["restaurant"] and original["restaurant"]["id"] != view["restaurant"]["id"]
        ),
    )


async def plan_meal(db, user, args):
    spec = args.meal or args.propose
    require(not args.city or args.city == user.profile["city"], "CITY_MISMATCH")
    limits = tighten(user.cart["limits"], args.constraints)
    limits = tighten(limits, Limits(diet="veg" if args.veg else None, max_total=args.max_price))
    limits = tighten(
        limits,
        Limits(
            max_total=spec.max_total,
            exclude_allergens=[a for slot in spec.slots for a in slot.exclude_allergens],
        ),
    )
    stores, dishes = await load_catalog(db, user.profile)
    best, complete = await asyncio.to_thread(
        solve, stores, dishes, spec, effective(user.profile, limits), args
    )
    results = []
    for _, lines, selected in best:
        allocations = [
            dict(
                slot=i + 1,
                dish_id=code,
                quantity=slot.quantity,
                diet=slot.diet,
                require_type=slot.require_type,
                max_total=slot.max_total,
            )
            for i, (code, slot) in enumerate(zip(selected, spec.slots, strict=True))
        ]
        results.append(await propose(db, user, lines, limits, allocations))
    return dict(
        restaurants=[],
        proposals=results,
        exhaustive=complete,
        empty_reason=None if results else ("NO_MATCHING_MEAL" if complete else "NARROW_SEARCH"),
    )


async def resolve(db, user, args):
    proposal = await db.get(Proposal, args.proposal_id)
    require(proposal and proposal.owner == user.id, "NOT_FOUND", 404)
    require(
        proposal.version == user.cart["version"] and proposal.expires > datetime.now(UTC),
        "STALE_PROPOSAL",
    )
    snapshot = proposal.snapshot
    if source := snapshot.get("source"):
        draft = await db.get(Draft, source["draft"], with_for_update=True)
        require(
            draft
            and draft.owner == user.id
            and draft.frozen
            and draft.version == source["version"]
            and draft.expires > datetime.now(UTC),
            "STALE_DRAFT",
        )
        from .groups import validate

        lines, limits, allocations = await validate(db, draft, draft.data["members"])
        require(
            lines == snapshot["lines"]
            and limits == snapshot["limits"]
            and allocations == snapshot["allocations"],
            "STALE_DRAFT",
        )
        draft.data = {**draft.data, "applied": True}
        draft.version += 1
    return snapshot
