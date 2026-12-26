from sqlalchemy import select

from app.db.models import User

from .catalog import effective, load_catalog, tighten, violation
from .contracts import Limits
from .errors import require


async def validate(db, draft, members):
    users = {u.id: u for u in await db.scalars(select(User).where(User.id.in_(members)))}
    host = users[draft.owner]
    limits = tighten(host.cart["limits"], Limits.model_validate(draft.data["constraints"]))
    limits = tighten(limits, Limits(max_total=draft.data["budget"]))
    # Guest exclusions are enforced internally, never copied into the host's visible preferences.
    limits["guest_exclusions"] = sorted(
        {a for person in users.values() for a in person.profile["allergens"]}
    )
    lines = {}
    allocations = []
    ids = [m["line"]["dish_id"] for m in members.values() if m["line"]]
    stores, dishes = await load_catalog(db, host.profile, ids)
    for uid, m in members.items():
        if not (line := m["line"]):
            continue
        qty = line["quantity"]
        code = line["dish_id"]
        dish = dishes.get(code)
        require(dish and dish["restaurant_id"] == draft.restaurant, "INELIGIBLE")
        for person in (host, users[uid]):
            require(
                not violation(
                    stores[draft.restaurant],
                    dish,
                    qty,
                    effective(person.profile, limits),
                    Limits.model_validate(draft.data["constraints"]),
                ),
                "INELIGIBLE",
            )
        amount = dish["unit_paise"] * qty
        require(
            amount <= draft.data["per_member"] * 100 and line.get("amount", amount) == amount,
            "INELIGIBLE",
        )
        line["amount"] = amount
        lines[code] = lines.get(code, 0) + qty
        require(lines[code] <= 50, "INELIGIBLE")
        allocations.append(
            dict(slot=m["id"], dish_id=code, quantity=qty, diet=users[uid].profile["diet"])
        )
    total = sum(dishes[k]["unit_paise"] * v for k, v in lines.items())
    require(total <= effective(host.profile, limits)["budget"] * 100, "INELIGIBLE")
    return lines, limits, allocations
