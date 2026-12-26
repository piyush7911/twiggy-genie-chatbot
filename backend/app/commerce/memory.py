from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import Order

from .catalog import effective, load_catalog, violation


async def suggestions(db, user, cart):
    prefs = user.preferences or {}
    if not prefs.get("opt_in") or cart["blocking_reasons"]:
        return []
    since = datetime.fromtimestamp(prefs.get("since", 0), UTC)
    orders = await db.scalars(
        select(Order)
        .where(Order.owner == user.id, Order.created >= since, Order.due.is_(None))
        .order_by(Order.created.desc())
        .limit(100)
    )
    history = {}
    for order in orders:
        if order.timeline["events"][-1]["status"] != "DELIVERED":
            continue
        for line in order.quote["lines"]:
            history.setdefault(line["id"], []).append(order.created)
    if not history:
        return []
    stores, dishes = await load_catalog(db, user.profile, list(history))
    policy = effective(user.profile, user.cart["limits"])
    policy["cap_paise"] -= cart["cart"]["total_paise"]
    policy["budget"] -= cart["cart"]["total_paise"] // 100
    result = []
    for key in sorted(history, key=lambda k: (-len(history[k]), -history[k][0].timestamp(), k)):
        dish = dishes.get(key)
        if not dish or user.cart["lines"].get(key, 0) >= 50:
            continue
        rid = dish["restaurant_id"]
        if user.cart.get("restaurant_id") not in (None, rid):
            continue
        if violation(stores[rid], dish, 1, policy):
            continue
        result.append(
            {
                **dish,
                "restaurant": stores[rid]["name"],
                "evidence": "usual" if len(history[key]) >= 2 else "last_time",
                "orders": len(history[key]),
            }
        )
        if len(result) == 3:
            break
    return result


async def previous_orders(db, user, weekday):
    """Most recent completed weekday in India. Never guess between multiple receipts."""
    from datetime import timedelta, timezone

    local = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    start = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(
        days=(local.weekday() - weekday) % 7 or 7
    )
    if not (user.preferences or {}).get("opt_in"):
        return []
    since = datetime.fromtimestamp(user.preferences.get("since", 0), UTC)
    rows = await db.scalars(
        select(Order)
        .where(
            Order.owner == user.id,
            Order.created >= max(start, since),
            Order.created < start + timedelta(days=1),
            Order.due.is_(None),
        )
        .order_by(Order.created.desc())
        .limit(20)
    )
    return [
        {
            "date": row.created.isoformat(),
            "lines": [
                {"dish_id": line["id"], "quantity": line["quantity"]}
                for line in row.quote["lines"]
            ],
        }
        for row in rows
        if row.timeline["events"][-1]["status"] == "DELIVERED"
    ]
